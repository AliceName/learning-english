import type { SpeakingAssessment } from "./speaking";

/**
 * Per-sound pronunciation lessons for Vietnamese learners (US English). IPA symbols, CMU phone codes and minimal
 * pairs are linguistic facts; the notes, words, phrases and sentences are written for LEWA. Mouth guidance comes
 * from `phoneGuidance` (lib/pronunciation-feedback.ts), keyed by the same CMU codes the scorer returns.
 */
export type SoundKind = "vowel" | "diphthong" | "consonant" | "final";
export type SoundLevel = "easy" | "medium" | "hard";
export type PronunciationSound = {
  slug: string; ipa: string; cmu: string; kind: SoundKind; level: SoundLevel;
  keyword: string; keywordIpa: string; keywordVi: string;
  pairs: [string, string][];
  mistake: string;
  words: string[]; phrases: string[]; sentences: string[];
};

export const soundKindLabels: Record<SoundKind, string> = { vowel: "Nguyên âm đơn", diphthong: "Nguyên âm đôi", consonant: "Phụ âm", final: "Âm cuối" };
export const soundLevelLabels: Record<SoundLevel, string> = { easy: "Dễ", medium: "Vừa", hard: "Khó" };

type Row = [slug: string, ipa: string, cmu: string, kind: SoundKind, level: SoundLevel, keyword: string, keywordIpa: string, keywordVi: string,
  pairs: [string, string][], mistake: string, words: string[], phrases: string[], sentences: string[]];

const rows: Row[] = [
  ["i-long", "iː", "IY", "vowel", "easy", "sheep", "/ʃiːp/", "con cừu", [["sheep", "ship"], ["leave", "live"]],
    "Hay đọc ngắn như chữ “i” tiếng Việt nên sheep nghe thành ship. Kéo dài âm và giữ môi hơi căng.",
    ["see", "tea", "green", "cheap", "sleep"], ["green tea", "see you next week"], ["We need to sleep.", "Please keep the seat clean."]],
  ["i-short", "ɪ", "IH", "vowel", "hard", "ship", "/ʃɪp/", "con tàu", [["ship", "sheep"], ["fill", "feel"]],
    "Hay kéo dài thành /iː/. Âm này ngắn, lưỡi thả lỏng và thấp hơn một chút.",
    ["sit", "big", "milk", "fish", "busy"], ["a big fish", "sit with him"], ["This is my sister.", "Is it in the bin?"]],
  ["e", "ɛ", "EH", "vowel", "medium", "bed", "/bɛd/", "cái giường", [["bed", "bad"], ["pen", "pan"]],
    "Hay mở miệng quá rộng nên bed nghe như bad. Miệng chỉ mở vừa.",
    ["red", "ten", "head", "friend", "egg"], ["ten red pens", "my best friend"], ["Get some bread.", "Let me help you."]],
  ["ae", "æ", "AE", "vowel", "hard", "cat", "/kæt/", "con mèo", [["bad", "bed"], ["man", "men"]],
    "Hay đọc như “e” tiếng Việt. Hạ hàm thấp hơn, miệng mở rộng sang hai bên.",
    ["cat", "map", "black", "hand", "happy"], ["a black cat", "pack a bag"], ["That man has a map.", "I am happy at last."]],
  ["a-long", "ɑː", "AA", "vowel", "easy", "car", "/kɑːr/", "xe hơi", [["cart", "cut"], ["calm", "come"]],
    "Hay đọc ngắn. Mở rộng miệng, lưỡi thấp và giữ âm lâu hơn.",
    ["car", "hot", "father", "stop", "box"], ["a hot pot", "stop the car"], ["My father got a job.", "The box is on top."]],
  ["uh", "ʌ", "AH", "vowel", "medium", "cup", "/kʌp/", "cái cốc", [["cup", "cap"], ["luck", "lock"]],
    "Hay đọc thành “ă” hoặc “o”. Miệng mở vừa, lưỡi ở giữa, âm ngắn và thả lỏng.",
    ["cup", "sun", "love", "money", "bus"], ["a cup of tea", "run for the bus"], ["My mother loves the sun.", "Come up for lunch."]],
  ["aw", "ɔː", "AO", "vowel", "medium", "saw", "/sɔː/", "đã thấy", [["caught", "cot"], ["walk", "work"]],
    "Giọng Mỹ thường gần /ɑː/; tròn môi nhẹ và nghe mẫu để bắt chước.",
    ["saw", "walk", "talk", "small", "water"], ["a long walk", "talk to all"], ["I saw a small dog.", "We walked to the hall."]],
  ["u-short", "ʊ", "UH", "vowel", "medium", "book", "/bʊk/", "quyển sách", [["full", "fool"], ["pull", "pool"]],
    "Hay kéo dài thành /uː/. Âm ngắn, môi tròn nhẹ và thả lỏng.",
    ["book", "good", "foot", "cook", "could"], ["a good book", "look at the cook"], ["Put the book on the shelf.", "You should cook it."]],
  ["u-long", "uː", "UW", "vowel", "easy", "food", "/fuːd/", "đồ ăn", [["pool", "pull"], ["fool", "full"]],
    "Tròn môi và kéo dài; đừng ngắt ngang như “u” tiếng Việt.",
    ["food", "blue", "school", "move", "true"], ["a blue moon", "new shoes"], ["Do you like school food?", "Who moved to the room?"]],
  ["er", "ɝ", "ER", "vowel", "hard", "bird", "/bɝd/", "con chim", [["bird", "bud"], ["work", "walk"]],
    "Hay đọc thành “ơ” không có /r/. Lưỡi cong lùi, không chạm vòm miệng, giữ âm /r/ suốt âm tiết.",
    ["bird", "work", "girl", "first", "learn"], ["the first girl", "learn to work"], ["The bird is early.", "Her nurse works on Thursday."]],
  ["schwa", "ə", "AH", "vowel", "medium", "about", "/əˈbaʊt/", "về, khoảng", [["a lot", "allot"], ["the", "thee"]],
    "Âm yếu trong âm tiết không nhấn. Hay đọc rõ từng chữ; hãy đọc lướt, nhẹ và ngắn.",
    ["about", "banana", "today", "sofa", "again"], ["a cup of tea", "go to the park"], ["I was about to go.", "She bought a banana today."]],
  ["ei", "eɪ", "EY", "diphthong", "medium", "face", "/feɪs/", "khuôn mặt", [["late", "let"], ["pain", "pen"]],
    "Hay đọc thành “ê” đơn. Lướt từ /e/ sang /ɪ/ trong một âm tiết.",
    ["day", "name", "rain", "late", "great"], ["a rainy day", "play a game"], ["They came late today.", "Say my name again."]],
  ["ai", "aɪ", "AY", "diphthong", "easy", "my", "/maɪ/", "của tôi", [["light", "lot"], ["wide", "wade"]],
    "Gần “ai” tiếng Việt; giữ lướt mượt và đủ dài.",
    ["my", "time", "light", "nice", "white"], ["a nice time", "fly a kite"], ["I like my bike.", "The light is bright tonight."]],
  ["oi", "ɔɪ", "OY", "diphthong", "easy", "boy", "/bɔɪ/", "cậu bé", [["boy", "bay"], ["toy", "tie"]],
    "Gần “oi” tiếng Việt; bắt đầu môi tròn rồi lướt sang /ɪ/.",
    ["boy", "toy", "coin", "noise", "enjoy"], ["a noisy toy", "enjoy the choice"], ["The boy enjoys his toy.", "Avoid the noise."]],
  ["ou", "oʊ", "OW", "diphthong", "medium", "go", "/ɡoʊ/", "đi", [["coat", "caught"], ["low", "law"]],
    "Hay đọc thành “ô” đơn. Lướt sang /ʊ/, môi tròn dần ở cuối.",
    ["go", "home", "phone", "road", "know"], ["go home", "a cold nose"], ["I know the road home.", "Don't open the window."]],
  ["au", "aʊ", "AW", "diphthong", "easy", "now", "/naʊ/", "bây giờ", [["town", "tone"], ["loud", "load"]],
    "Gần “ao” tiếng Việt; tròn môi dần ở cuối âm.",
    ["now", "house", "town", "loud", "about"], ["a loud sound", "around the house"], ["How about now?", "The town is down south."]],
  ["p", "p", "P", "consonant", "easy", "pen", "/pɛn/", "cây bút", [["pea", "bee"], ["cap", "cab"]],
    "Ở cuối từ người Việt hay nuốt mất /p/. Ở đầu từ cần bật hơi rõ.",
    ["pen", "paper", "happy", "stop", "cup"], ["a paper cup", "stop the pop"], ["Put the pen in the cup.", "Please keep the paper."]],
  ["b", "b", "B", "consonant", "easy", "bag", "/bæɡ/", "cái túi", [["bat", "pat"], ["cab", "cap"]],
    "Ở cuối từ hay đọc thành /p/ hoặc bỏ mất. Giữ rung cổ đến hết âm.",
    ["bag", "baby", "job", "rabbit", "club"], ["a big bag", "join the club"], ["Bob has a new job.", "The baby is in bed."]],
  ["t", "t", "T", "consonant", "medium", "tea", "/tiː/", "trà", [["tie", "die"], ["bat", "bad"]],
    "Hay đọc như “th” tiếng Việt (bật hơi quá mạnh) hoặc nuốt /t/ cuối.",
    ["tea", "time", "water", "cat", "eight"], ["take a taxi", "at eight"], ["It is time to eat.", "Don't touch the hot pot."]],
  ["d", "d", "D", "consonant", "easy", "day", "/deɪ/", "ngày", [["do", "two"], ["bed", "bet"]],
    "Hay đọc như “đ” tiếng Việt (đầu lưỡi chạm răng). Đặt đầu lưỡi ở lợi trên.",
    ["day", "dog", "door", "bed", "good"], ["a good day", "open the door"], ["My dad had a dog.", "Did you do it?"]],
  ["k", "k", "K", "consonant", "easy", "key", "/kiː/", "chìa khóa", [["coat", "goat"], ["back", "bag"]],
    "Ở cuối từ hay bỏ mất /k/ (book → boo). Đóng phần sau lưỡi rõ.",
    ["key", "cake", "book", "school", "back"], ["a black cake", "come back"], ["Can I keep the key?", "Look at the clock."]],
  ["g", "ɡ", "G", "consonant", "medium", "go", "/ɡoʊ/", "đi", [["goat", "coat"], ["bag", "back"]],
    "Ở cuối từ hay đọc thành /k/. Giữ rung cổ.",
    ["go", "game", "big", "dog", "egg"], ["a big egg", "go again"], ["The dog got a bag.", "Give me a good game."]],
  ["f", "f", "F", "consonant", "easy", "fine", "/faɪn/", "ổn", [["fan", "van"], ["leaf", "leave"]],
    "Ở cuối từ hay bỏ mất. Răng trên chạm môi dưới và thổi hơi.",
    ["fine", "coffee", "life", "phone", "laugh"], ["a free coffee", "half of it"], ["I feel fine.", "Five friends left for France."]],
  ["v", "v", "V", "consonant", "medium", "voice", "/vɔɪs/", "giọng nói", [["van", "fan"], ["vest", "west"]],
    "Hay đọc thành /f/ hoặc /w/ khi ở cuối từ. Răng chạm môi và rung cổ.",
    ["voice", "very", "seven", "live", "five"], ["very nice", "love to live"], ["I have seven videos.", "Give him a visit."]],
  ["th-voiceless", "θ", "TH", "consonant", "hard", "think", "/θɪŋk/", "nghĩ", [["think", "sink"], ["thin", "tin"]],
    "Hay đọc thành “th” hoặc “t” tiếng Việt. Đặt đầu lưỡi giữa hai hàm răng và thổi hơi.",
    ["think", "three", "thank", "mouth", "birthday"], ["thank you", "three things"], ["I think it's Thursday.", "Happy birthday to both of you."]],
  ["th-voiced", "ð", "DH", "consonant", "hard", "this", "/ðɪs/", "cái này", [["they", "day"], ["then", "den"]],
    "Hay đọc thành “đ” hoặc “d”. Đầu lưỡi giữa hai hàm răng và rung cổ.",
    ["this", "that", "mother", "they", "with"], ["this and that", "with them"], ["They are my brothers.", "There is the other one."]],
  ["s", "s", "S", "consonant", "medium", "see", "/siː/", "nhìn thấy", [["sink", "think"], ["see", "she"]],
    "Hay đọc thành “x” mạnh như /ʃ/. Đầu lưỡi gần lợi trên, hơi đi qua khe hẹp.",
    ["see", "sun", "city", "bus", "nice"], ["six sisters", "a nice city"], ["Sam sees the sea.", "Sit on the bus."]],
  ["z", "z", "Z", "consonant", "hard", "zoo", "/zuː/", "sở thú", [["zip", "sip"], ["rise", "rice"]],
    "Tiếng Việt không có âm này nên hay đọc thành /s/ hoặc /d/. Giữ như /s/ nhưng rung cổ.",
    ["zoo", "zero", "easy", "rose", "music"], ["a busy zoo", "easy music"], ["The zoo is busy.", "These roses are lovely."]],
  ["sh", "ʃ", "SH", "consonant", "hard", "she", "/ʃiː/", "cô ấy", [["she", "see"], ["ship", "sip"]],
    "Hay đọc như “s” tiếng Việt. Lưỡi lùi sau một chút, môi hơi tròn và đưa ra trước.",
    ["she", "shop", "fish", "wash", "sugar"], ["a fish shop", "wash the dish"], ["She sells shoes.", "Shut the shop."]],
  ["zh", "ʒ", "ZH", "consonant", "hard", "measure", "/ˈmɛʒər/", "đo lường", [["measure", "mesher"], ["vision", "fission"]],
    "Âm hiếm, hay đọc thành /z/ hoặc /ʃ/. Giữ vị trí /ʃ/ và rung cổ.",
    ["measure", "usual", "vision", "pleasure", "television"], ["as usual", "a pleasure to meet you"], ["It is a pleasure.", "We watched television as usual."]],
  ["ch", "tʃ", "CH", "consonant", "hard", "chair", "/tʃɛr/", "cái ghế", [["chair", "share"], ["cheap", "sheep"]],
    "Hay đọc như “ch” tiếng Việt (không bật). Chặn hơi ở lợi rồi bật thành /ʃ/.",
    ["chair", "cheese", "teacher", "watch", "lunch"], ["cheap cheese", "watch a match"], ["The teacher has a chair.", "Choose a chicken lunch."]],
  ["j", "dʒ", "JH", "consonant", "hard", "job", "/dʒɑːb/", "công việc", [["jet", "yet"], ["joke", "yoke"]],
    "Hay đọc như “gi” tiếng Việt. Chặn hơi ở lợi, bật ra và rung cổ.",
    ["job", "juice", "orange", "large", "bridge"], ["orange juice", "a large bridge"], ["John has a new job.", "Jenny enjoys jazz."]],
  ["m", "m", "M", "consonant", "easy", "man", "/mæn/", "người đàn ông", [["mail", "nail"], ["some", "sun"]],
    "Gần “m” tiếng Việt; giữ trọn âm ở cuối từ.",
    ["man", "mother", "summer", "time", "come"], ["my mom", "some more"], ["My mother makes milk tea.", "Come home in summer."]],
  ["n", "n", "N", "consonant", "easy", "no", "/noʊ/", "không", [["night", "light"], ["sun", "sum"]],
    "Hay lẫn /n/ cuối với /ŋ/. Đầu lưỡi chạm lợi trên.",
    ["no", "nine", "dinner", "sun", "green"], ["nine new names", "in the sun"], ["Nancy needs a pen.", "Turn on the fan."]],
  ["ng", "ŋ", "NG", "consonant", "medium", "sing", "/sɪŋ/", "hát", [["sing", "sin"], ["thing", "thin"]],
    "Hay thêm /g/ phía sau hoặc đọc thành /n/. Nâng sau lưỡi, hơi đi qua mũi.",
    ["sing", "long", "morning", "thing", "young"], ["a long song", "good morning"], ["The king is singing.", "I'm thinking of something."]],
  ["h", "h", "HH", "consonant", "easy", "house", "/haʊs/", "ngôi nhà", [["hat", "at"], ["hold", "old"]],
    "Gần “h” tiếng Việt; đừng bỏ âm ở đầu từ (hat → at).",
    ["house", "happy", "hello", "behind", "who"], ["hold my hand", "a happy home"], ["He has a hat.", "Help him with his homework."]],
  ["l", "l", "L", "consonant", "medium", "light", "/laɪt/", "ánh sáng", [["light", "right"], ["long", "wrong"]],
    "Ở cuối từ hay bỏ mất (feel → fee) hoặc đọc thành “n”. Giữ đầu lưỡi ở lợi đến hết.",
    ["light", "love", "hello", "feel", "school"], ["a little girl", "fill the bottle"], ["Lily likes yellow.", "I will call you."]],
  ["r", "r", "R", "consonant", "hard", "red", "/rɛd/", "màu đỏ", [["right", "light"], ["rice", "lice"]],
    "Hay đọc như “r” rung hoặc “z/d” giọng Bắc. Cong lưỡi lùi, không chạm vòm, không rung đầu lưỡi.",
    ["red", "rice", "very", "car", "door"], ["red roses", "around the corner"], ["Read the rules.", "Rachel writes every morning."]],
  ["y", "j", "Y", "consonant", "easy", "yes", "/jɛs/", "vâng", [["yet", "jet"], ["year", "ear"]],
    "Gần “d/gi” giọng Nam; lướt nhanh sang nguyên âm sau.",
    ["yes", "you", "yellow", "year", "young"], ["yes you can", "a yellow yo-yo"], ["You are young.", "See you next year."]],
  ["w", "w", "W", "consonant", "easy", "we", "/wiː/", "chúng tôi", [["west", "vest"], ["wine", "vine"]],
    "Hay đọc thành /v/ hoặc “qu”. Tròn môi rồi mở nhanh, răng không chạm môi.",
    ["we", "water", "week", "window", "away"], ["a warm week", "walk away"], ["We want water.", "Wait for one week."]],
  ["final-t", "-t", "T", "final", "hard", "cat", "/kæt/", "con mèo", [["cat", "cap"], ["light", "lie"]],
    "Người Việt hay nuốt /t/ cuối (cat → ca). Chạm lưỡi vào lợi, có thể bật nhẹ.",
    ["cat", "eight", "night", "hot", "street"], ["eat out", "a hot night"], ["I bought a hat.", "Let's meet at eight."]],
  ["final-k", "-k", "K", "final", "hard", "back", "/bæk/", "phía sau", [["back", "bat"], ["like", "lie"]],
    "Hay nuốt /k/ cuối (book → boo). Đóng phần sau lưỡi rõ ở cuối từ.",
    ["back", "book", "like", "week", "milk"], ["a black book", "next week"], ["I like that book.", "Take the milk back."]],
  ["final-s", "-s", "S", "final", "hard", "cats", "/kæts/", "những con mèo", [["cats", "cat"], ["rice", "rye"]],
    "Hay bỏ /s/ ở số nhiều và ngôi thứ ba (he like). Giữ âm /s/ rõ ở cuối.",
    ["cats", "books", "likes", "maps", "rice"], ["two cats", "she likes it"], ["He likes cats.", "She makes cakes on weekends."]],
  ["final-d", "-d (-ed)", "D", "final", "hard", "played", "/pleɪd/", "đã chơi", [["played", "play"], ["bed", "bet"]],
    "Hay bỏ đuôi -ed (played → play). Ở các từ này -ed đọc /d/: chạm lưỡi lợi và rung cổ.",
    ["played", "called", "opened", "lived", "moved"], ["I played games", "we moved here"], ["We played football.", "She called me and smiled."]],
];

export const pronunciationSounds: PronunciationSound[] = rows.map(([slug, ipa, cmu, kind, level, keyword, keywordIpa, keywordVi, pairs, mistake, words, phrases, sentences]) =>
  ({ slug, ipa, cmu, kind, level, keyword, keywordIpa, keywordVi, pairs, mistake, words, phrases, sentences }));

export function findSound(slug: string) { return pronunciationSounds.find(sound => sound.slug === slug); }

/** Thresholds from SPEAKING.md: below 1.10 needs practice, below 1.50 listen again, else good. */
export type SoundTone = "good" | "listen" | "practice" | "unassessed";
export type SoundScore = { score: number | null; count: number; tone: SoundTone };

/**
 * The learner's score for one sound in a scored attempt: the mean of every matching phone (stress digits ignored).
 * Final-sound lessons only count the last phone of each word. Words the scorer did not assess are skipped.
 */
export function soundScore(assessment: SpeakingAssessment, sound: Pick<PronunciationSound, "cmu" | "kind">,
  practiceThreshold = 1.1, reviewThreshold = 1.5): SoundScore {
  if (assessment.interpretation?.feedbackMode === "record_again")
    return { score: null, count: 0, tone: "unassessed" };
  const scores: number[] = [];
  for (const word of assessment.words) {
    if (word.status !== "scored") continue;
    // A partially scored word can end in an unsupported phone.
    if (sound.kind === "final" && word.reason?.trim()) continue;
    const phones = sound.kind === "final" ? word.phones.slice(-1) : word.phones;
    for (const phone of phones) if (phone.sourcePhone.replace(/[0-2]$/, "") === sound.cmu) scores.push(phone.score);
  }
  if (!scores.length) return { score: null, count: 0, tone: "unassessed" };
  const score = Math.round(100 * scores.reduce((sum, value) => sum + value, 0) / scores.length) / 100;
  return { score, count: scores.length, tone: score < practiceThreshold ? "practice" : score < reviewThreshold ? "listen" : "good" };
}

export type SoundProgress = Record<string, { best: number; attempts: number }>;
export const soundProgressKey = (account: string) => `lewa:sound-progress:${account}`;

export function readSoundProgress(account: string): SoundProgress {
  try {
    const value: unknown = JSON.parse(window.localStorage.getItem(soundProgressKey(account)) ?? "{}");
    return value && typeof value === "object" ? value as SoundProgress : {};
  } catch { return {}; }
}

export function addSoundProgress(progress: SoundProgress, slug: string, score: number | null): SoundProgress {
  if (score === null) return progress;
  const current = progress[slug] ?? { best: 0, attempts: 0 };
  return { ...progress, [slug]: { best: Math.max(current.best, score), attempts: current.attempts + 1 } };
}
