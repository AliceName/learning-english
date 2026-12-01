/**
 * Topic vocabulary for the Writing page. Hand-written for LEWA (not copied from any corpus or
 * other site): short, common phrases with a Vietnamese meaning and an example sentence.
 * A task is matched to themes by English keywords in its topic, title and prompt, so library
 * tasks and custom topics use the same lists. No CEFR level is attached to a phrase.
 */
export type VocabularyItem = { term: string; meaning: string; example: string };
export type VocabularyTheme = { key: string; label: string; keywords: RegExp; items: VocabularyItem[] };

const item = (term: string, meaning: string, example: string): VocabularyItem => ({ term, meaning, example });

export const vocabularyThemes: VocabularyTheme[] = [
  { key: "free-time", label: "Thời gian rảnh và sở thích", keywords: /\b(free time|hobby|hobbies|indoor|outdoor|weekend|activit)/i, items: [
    item("spend time (doing sth)", "dành thời gian (làm gì)", "I spend most of my free time reading comics."),
    item("be into sth", "rất thích, mê cái gì", "My brother is really into board games."),
    item("take up a hobby", "bắt đầu một sở thích mới", "Last year I took up painting to relax."),
    item("hang out with friends", "đi chơi với bạn bè", "On Saturdays I usually hang out with my friends in the park."),
    item("once a week", "mỗi tuần một lần", "I go swimming once a week."),
    item("help me relax", "giúp tôi thư giãn", "Listening to music helps me relax after school."),
    item("look forward to sth", "mong chờ điều gì", "I always look forward to the weekend."),
    item("keep busy", "bận rộn, không để mình rảnh", "Gardening keeps my grandparents busy."),
  ] },
  { key: "food", label: "Đồ ăn và bữa ăn", keywords: /\b(food|eat|dinner|lunch|breakfast|meal|restaurant|cook|dish)/i, items: [
    item("traditional dish", "món ăn truyền thống", "Pho is a traditional dish in Vietnam."),
    item("be made from / with", "được làm từ / với", "Banh chung is made from sticky rice, pork and beans."),
    item("taste delicious", "có vị rất ngon", "The soup tastes delicious when it is hot."),
    item("a balanced diet", "chế độ ăn cân bằng", "A balanced diet includes vegetables, fruit and protein."),
    item("eat out", "ăn ở ngoài (nhà hàng)", "We eat out on special occasions."),
    item("home-made", "tự làm ở nhà", "My mother's home-made cakes are the best."),
    item("be allergic to sth", "bị dị ứng với cái gì", "I can't eat prawns because I'm allergic to seafood."),
    item("my favourite food is…", "món ăn yêu thích của tôi là…", "My favourite food is grilled fish with rice."),
  ] },
  { key: "celebrations", label: "Tiệc và dịp đặc biệt", keywords: /\b(party|parties|birthday|celebrat|invit|festival|wedding|holiday season)/i, items: [
    item("celebrate sth", "tổ chức mừng điều gì", "We celebrated my grandmother's 80th birthday at home."),
    item("throw a party", "tổ chức một bữa tiệc", "My friends threw a surprise party for me."),
    item("invite sb to sth", "mời ai đến đâu", "Thank you for inviting me to your party."),
    item("I'm afraid I can't come", "e rằng mình không đến được", "I'm afraid I can't come on Saturday because I have an exam."),
    item("have a great time", "có khoảng thời gian rất vui", "I hope you had a great time at the party."),
    item("give sb a present", "tặng ai một món quà", "My parents gave me a bike as a birthday present."),
    item("make up for sth", "bù lại cho điều gì", "Let's meet next week to make up for it."),
    item("family gathering", "buổi họp mặt gia đình", "Tet is the biggest family gathering of the year."),
  ] },
  { key: "school", label: "Trường học và việc học", keywords: /\b(school|teacher|student|subject|class|study|studying|universit|lesson|homework|exam)/i, items: [
    item("do well in (a subject)", "học tốt (môn nào)", "She does well in maths because she practises every day."),
    item("pass / fail an exam", "đỗ / trượt một kỳ thi", "I studied hard so that I could pass the exam."),
    item("make progress", "tiến bộ", "I have made a lot of progress in English this year."),
    item("pay attention", "chú ý", "It is hard to pay attention in long lessons."),
    item("a wide range of subjects", "nhiều môn học khác nhau", "Our school offers a wide range of subjects."),
    item("set a goal", "đặt mục tiêu", "This year I have set a goal to read one book a month."),
    item("work in groups", "làm việc nhóm", "We often work in groups in science lessons."),
    item("hand in (homework)", "nộp (bài tập)", "Please hand in your homework on Friday."),
  ] },
  { key: "languages", label: "Học ngoại ngữ", keywords: /\b(english|language|foreign|speak|vocabulary|grammar)/i, items: [
    item("improve my English", "cải thiện tiếng Anh của tôi", "I watch films with subtitles to improve my English."),
    item("communicate with", "giao tiếp với", "English helps me communicate with people from other countries."),
    item("a native speaker", "người bản ngữ", "Talking to a native speaker made me more confident."),
    item("be fluent in", "nói thành thạo (ngôn ngữ)", "My aunt is fluent in French and Japanese."),
    item("make mistakes", "mắc lỗi", "It is normal to make mistakes when you learn a language."),
    item("job opportunities", "cơ hội việc làm", "Speaking English gives you more job opportunities."),
    item("practise speaking", "luyện nói", "I practise speaking with my classmates every day."),
    item("look up a word", "tra một từ", "When I don't know a word, I look it up in a dictionary."),
  ] },
  { key: "health", label: "Sức khỏe và thể thao", keywords: /\b(exercise|health|healthy|sport|gym|sleep|fit|active|inactive|running|football)/i, items: [
    item("stay healthy", "giữ sức khỏe", "Walking every day helps me stay healthy."),
    item("do exercise", "tập thể dục", "Doctors say we should do exercise for 30 minutes a day."),
    item("keep fit", "giữ dáng, giữ thể lực", "My father plays badminton to keep fit."),
    item("get enough sleep", "ngủ đủ giấc", "Teenagers need to get enough sleep to concentrate at school."),
    item("reduce stress", "giảm căng thẳng", "Sport is a good way to reduce stress."),
    item("an inactive lifestyle", "lối sống ít vận động", "An inactive lifestyle can cause health problems."),
    item("be good for sb", "tốt cho ai", "Fresh fruit is good for you."),
    item("join a team", "tham gia một đội", "I joined the school volleyball team last year."),
  ] },
  { key: "technology", label: "Công nghệ và truyền thông", keywords: /\b(computer|phone|mobile|video game|game|internet|online|technolog|tablet|television|tv|screen)/i, items: [
    item("spend too much time on sth", "dành quá nhiều thời gian cho cái gì", "Many children spend too much time on their phones."),
    item("be addicted to sth", "nghiện cái gì", "Some players become addicted to online games."),
    item("search for information", "tìm kiếm thông tin", "I use the computer to search for information for my projects."),
    item("keep in touch with", "giữ liên lạc với", "Social media helps me keep in touch with old friends."),
    item("screen time", "thời gian dùng màn hình", "Parents often limit their children's screen time."),
    item("have a negative effect on", "có tác động xấu đến", "Playing games late at night has a negative effect on sleep."),
    item("educational programmes", "chương trình mang tính giáo dục", "Some TV channels show educational programmes about nature."),
    item("go online", "lên mạng", "I go online every evening to chat with my cousins."),
  ] },
  { key: "travel", label: "Du lịch và chuyến đi", keywords: /\b(travel|trip|holiday|museum|abroad|visit|journey|tourist|tour)/i, items: [
    item("go on a trip", "đi một chuyến (du lịch, dã ngoại)", "Last month our class went on a trip to Ha Long Bay."),
    item("go sightseeing", "đi tham quan", "We went sightseeing in the old town all morning."),
    item("it was worth it", "rất đáng (công, tiền)", "The journey was long, but it was worth it."),
    item("broaden your horizons", "mở rộng tầm nhìn", "Travelling abroad broadens your horizons."),
    item("a once-in-a-lifetime experience", "trải nghiệm có một không hai", "Seeing the northern lights was a once-in-a-lifetime experience."),
    item("book a ticket", "đặt vé", "We booked our train tickets two weeks before."),
    item("local people", "người dân địa phương", "The local people were very friendly and helpful."),
    item("meet at (time / place)", "gặp nhau lúc / ở", "Let's meet at the museum entrance at 9 o'clock."),
  ] },
  { key: "music-films", label: "Âm nhạc và phim ảnh", keywords: /\b(music|concert|film|movie|song|singer|band|instrument|cinema|actor)/i, items: [
    item("my favourite film is…", "bộ phim yêu thích của tôi là…", "My favourite film is a cartoon about a brave little robot."),
    item("be set in (place / time)", "lấy bối cảnh ở", "The film is set in a small village in Japan."),
    item("the main character", "nhân vật chính", "The main character is a girl who wants to become a pilot."),
    item("I'd highly recommend it", "mình rất khuyên nên xem / nghe", "If you like adventure stories, I'd highly recommend it."),
    item("play an instrument", "chơi một nhạc cụ", "Learning to play an instrument takes a lot of practice."),
    item("the atmosphere was amazing", "không khí rất tuyệt", "The concert was crowded, but the atmosphere was amazing."),
    item("put sb in a good mood", "làm ai vui lên", "Upbeat songs always put me in a good mood."),
    item("a happy ending", "kết thúc có hậu", "I prefer films with a happy ending."),
  ] },
  { key: "work", label: "Công việc và tiền bạc", keywords: /\b(office|job|work|career|doctor|money|wealth|salary|employ|rural|cubicle)/i, items: [
    item("earn a living", "kiếm sống", "Many people move to the city to earn a living."),
    item("a high salary", "mức lương cao", "Doctors in big cities often get a high salary."),
    item("working conditions", "điều kiện làm việc", "Good working conditions make employees happier."),
    item("work as a team", "làm việc theo nhóm", "An open office helps staff work as a team."),
    item("concentrate on sth", "tập trung vào việc gì", "It is difficult to concentrate on my work when it is noisy."),
    item("make a difference", "tạo ra sự khác biệt (tích cực)", "Doctors in rural areas can really make a difference."),
    item("job satisfaction", "sự hài lòng với công việc", "For me, job satisfaction is more important than money."),
    item("in the long term", "về lâu dài", "In the long term, health is worth more than wealth."),
  ] },
  { key: "places", label: "Quê hương và nơi chốn", keywords: /\b(home ?town|town|city|village|countryside|country|place|brochure|area)/i, items: [
    item("be located in", "nằm ở", "My home town is located in the south of Vietnam."),
    item("be famous for", "nổi tiếng về", "Hue is famous for its royal tombs and food."),
    item("a must-see place", "nơi nhất định phải đến", "The night market is a must-see place for visitors."),
    item("peaceful and quiet", "yên bình và tĩnh lặng", "The countryside is peaceful and quiet."),
    item("crowded and noisy", "đông đúc và ồn ào", "The city centre is crowded and noisy at rush hour."),
    item("there is / there are…", "có…", "There are many beautiful beaches near my town."),
    item("the best time to visit", "thời điểm đẹp nhất để đến", "The best time to visit is in spring."),
    item("get around", "đi lại (trong thành phố)", "It is easy to get around by bus or motorbike."),
  ] },
  { key: "nature", label: "Thiên nhiên, động vật, mùa", keywords: /\b(zoo|animal|season|nature|weather|spring|summer|autumn|winter|environment)/i, items: [
    item("in the wild", "trong tự nhiên hoang dã", "Animals belong in the wild, not in cages."),
    item("protect endangered species", "bảo vệ loài có nguy cơ tuyệt chủng", "Some zoos help protect endangered species."),
    item("natural habitat", "môi trường sống tự nhiên", "A zoo cannot copy an animal's natural habitat."),
    item("my favourite season is…", "mùa yêu thích của tôi là…", "My favourite season is autumn because it is cool and dry."),
    item("the weather gets warmer / colder", "trời ấm / lạnh dần", "In March the weather gets warmer."),
    item("enjoy the outdoors", "tận hưởng không gian ngoài trời", "In summer I enjoy the outdoors with my friends."),
    item("raise awareness", "nâng cao nhận thức", "School trips to the zoo can raise awareness about animals."),
    item("take care of", "chăm sóc", "Zookeepers take care of the animals every day."),
  ] },
  { key: "society", label: "Xã hội và giá trị sống", keywords: /\b(truth|lie|lying|honest|volunteer|life|lives|ban|rule|public|communit|society|requirement)/i, items: [
    item("tell the truth / tell a lie", "nói thật / nói dối", "It is not always easy to tell the truth."),
    item("hurt sb's feelings", "làm tổn thương ai", "Sometimes people lie so that they don't hurt someone's feelings."),
    item("help the community", "giúp đỡ cộng đồng", "Volunteer work helps the community and the volunteers."),
    item("gain experience", "tích lũy kinh nghiệm", "Students gain experience by working in local charities."),
    item("respect other people", "tôn trọng người khác", "We should respect other people in public places."),
    item("in public places", "ở nơi công cộng", "Talking loudly on the phone in public places is rude."),
    item("on the one hand… on the other hand…", "một mặt… mặt khác…", "On the one hand, the rule is strict; on the other hand, it protects people."),
    item("have the right to", "có quyền", "Everyone has the right to choose how to live."),
  ] },
];

/** Useful phrases by task type: informal messages, opinion essays, and articles/reviews/reports. */
export const vocabularyGenres: VocabularyTheme[] = [
  { key: "message", label: "Viết email, thư, lời nhắn", keywords: /\b(email|letter|note|message|postcard)\b/i, items: [
    item("Thanks for your email", "cảm ơn email của bạn", "Thanks for your email. It was great to hear from you."),
    item("I'm writing to tell you…", "mình viết để kể / báo cho bạn…", "I'm writing to tell you about my new school."),
    item("I'm sorry, but…", "rất tiếc, nhưng…", "I'm sorry, but I can't come to your party."),
    item("How about…?", "hay là… nhé?", "How about meeting at the café on Sunday?"),
    item("Don't forget to…", "đừng quên…", "Don't forget to water the plants every morning."),
    item("Let me know if…", "báo mình biết nếu…", "Let me know if you need anything."),
    item("Write back soon", "nhớ hồi âm sớm nhé", "Write back soon and tell me your news."),
    item("Best wishes", "thân chúc (lời kết thư)", "Best wishes, Lan"),
  ] },
  { key: "opinion", label: "Viết đoạn văn, bài nghị luận", keywords: /\b(essay|opinion|paragraphs|argument|agree|disagree|answer the question)/i, items: [
    item("In my opinion, …", "theo ý kiến của tôi, …", "In my opinion, students should learn music at school."),
    item("Firstly, … Secondly, …", "thứ nhất, … thứ hai, …", "Firstly, exercise keeps us healthy. Secondly, it reduces stress."),
    item("For example, …", "ví dụ, …", "For example, my cousin learnt English by watching films."),
    item("However, …", "tuy nhiên, …", "However, video games can also teach problem-solving."),
    item("Some people believe that…", "một số người cho rằng…", "Some people believe that zoos are cruel."),
    item("As a result, …", "kết quả là, …", "He played games every night. As a result, he was always tired."),
    item("It is true that…, but…", "đúng là…, nhưng…", "It is true that books are heavy, but they are easier on the eyes."),
    item("In conclusion, …", "tóm lại, …", "In conclusion, both options have advantages."),
  ] },
  { key: "article", label: "Viết bài báo, bài đánh giá, báo cáo", keywords: /\b(article|review|report|magazine|brochure|newspaper)\b/i, items: [
    item("Have you ever wondered…?", "bạn đã bao giờ tự hỏi…?", "Have you ever wondered what schools will look like in 50 years?"),
    item("Imagine…", "hãy tưởng tượng…", "Imagine a classroom without books or desks."),
    item("The main purpose of this report is…", "mục đích chính của báo cáo này là…", "The main purpose of this report is to describe our class goals."),
    item("One of the best things about… is…", "một trong những điều hay nhất về… là…", "One of the best things about the app is the instant feedback."),
    item("I would recommend…", "tôi khuyên…", "I would recommend this tool to anyone who wants to write better."),
    item("To sum up, …", "tóm lại, …", "To sum up, music makes our lives richer."),
    item("In the future, …", "trong tương lai, …", "In the future, people may travel by flying cars."),
    item("What do you think?", "bạn nghĩ sao?", "Would you like to study online? What do you think?"),
  ] },
];

export type TaskVocabulary = { themes: VocabularyTheme[]; genre: VocabularyTheme | null };

/**
 * Up to two topic themes (most keyword hits first) and one phrase list for the task type.
 * `text` is the task's English topic, title and prompt (or a custom topic).
 */
export function vocabularyFor(text: string, genre = ""): TaskVocabulary {
  const scored = vocabularyThemes.map(theme => ({ theme, hits: (text.match(new RegExp(theme.keywords.source, "gi")) ?? []).length }))
    .filter(entry => entry.hits > 0).sort((a, b) => b.hits - a.hits);
  // A second theme needs two keyword hits: one passing mention ("your teacher asks you…") is not the topic.
  return { themes: scored.filter((entry, index) => index === 0 || entry.hits >= 2).slice(0, 2).map(entry => entry.theme),
    genre: vocabularyGenres.find(entry => entry.keywords.test(genre)) ?? vocabularyGenres.find(entry => entry.keywords.test(text)) ?? null };
}

/** Same front text ignoring case and spacing, so a phrase is not saved twice into one deck. */
export function sameCardFront(a: string, b: string): boolean {
  const norm = (value: string) => value.trim().replace(/\s+/g, " ").toLocaleLowerCase("en");
  return norm(a) === norm(b);
}

/** Deck name proposed for one vocabulary group, e.g. "Từ vựng: Du lịch và chuyến đi". */
export function themeDeckTitle(label: string): string { return `Từ vựng: ${label}`; }

export type ThemeDeckPlan = { title: string; deckId: number | null; terms: string[] };

/**
 * Where each selected phrase goes when saving "by topic": one deck per vocabulary group, reusing
 * the learner's own deck with the same name (ignoring case) and otherwise proposing a new one.
 */
export function planThemeDecks(selected: readonly string[], groups: readonly VocabularyTheme[],
  decks: readonly { deckId: number; title: string; canEdit: boolean; isAdminDeck: boolean }[]): ThemeDeckPlan[] {
  const plans: ThemeDeckPlan[] = [];
  for (const term of selected) {
    const group = groups.find(candidate => candidate.items.some(entry => entry.term === term));
    if (!group) continue;
    const title = themeDeckTitle(group.label);
    let plan = plans.find(entry => entry.title === title);
    if (!plan) {
      const existing = decks.find(deck => deck.canEdit && !deck.isAdminDeck && sameCardFront(deck.title, title));
      plan = { title, deckId: existing?.deckId ?? null, terms: [] };
      plans.push(plan);
    }
    plan.terms.push(term);
  }
  return plans;
}

/** Error kinds that can become a vocabulary card (mirrors WritingCardCandidates on the server). */
const cardCategories = new Set(["SPELL", "PREP", "VERB", "NOUN", "ADJ", "ADV"]);

/**
 * Why "Từ bài của bạn" found nothing, in words a learner understands. Cards come only from spelling,
 * word-choice and preposition fixes, a short list of common phrases already in the essay, and upgrades.
 */
export function emptyVocabularyReason(errors: readonly { explanations?: readonly { category: string }[] | null }[]): string {
  const categories = errors.flatMap(error => error.explanations ?? []).map(explanation => explanation.category);
  if (!errors.length) return "AI không có chỗ sửa nào trong bài này, và bài chưa dùng cụm nào trong danh sách cụm thông dụng của LEWA.";
  if (!categories.some(category => cardCategories.has(category)))
    return "Các chỗ AI sửa trong bài đều là ngữ pháp hoặc dấu câu (chia động từ, số nhiều, mạo từ…). Loại lỗi này được luyện ở phần “Nên làm tiếp”, không làm thành thẻ từ vựng.";
  return "Có chỗ sửa về từ, nhưng chưa tách được một từ hoặc cụm rõ ràng để làm thẻ (ví dụ AI đề xuất viết lại cả cụm).";
}

/** Default deck for words taken from the learner's own essay. */
export const WRITING_DECK_TITLE = "Từ vựng từ bài viết";

/** The learner's own editable deck with this name (ignoring case and spacing), never a shared admin deck. */
export function ownDeckNamed<T extends { title: string; canEdit: boolean; isAdminDeck: boolean }>(decks: readonly T[], title: string): T | undefined {
  return decks.find(deck => deck.canEdit && !deck.isAdminDeck && sameCardFront(deck.title, title));
}

/**
 * Vietnamese meanings for the common phrases the server finds in essays (WritingCardCandidates),
 * written for LEWA. A whole phrase must not get the dictionary meaning of its first word.
 */
const essayPhraseMeanings: Record<string, string> = {
  "as a result": "kết quả là, vì vậy", "as a result of": "do, vì (nguyên nhân)", "draw a conclusion": "rút ra kết luận",
  "in addition to": "ngoài… ra, bên cạnh", "in front of": "ở phía trước", "in the long run": "về lâu dài",
  "keep a journal": "viết nhật ký", "look forward to": "mong chờ", "make an informed decision": "đưa ra quyết định sáng suốt (có đủ thông tin)",
  "make progress": "tiến bộ", "manage time": "quản lý thời gian", "meet a deadline": "kịp hạn chót",
  "on the other hand": "mặt khác", "pay attention to": "chú ý đến", "play a role in": "đóng vai trò trong",
  "problem-solving skills": "kỹ năng giải quyết vấn đề", "raise awareness": "nâng cao nhận thức",
  "take into account": "tính đến, cân nhắc", "take notes": "ghi chép", "take responsibility for": "chịu trách nhiệm về",
  "time management": "quản lý thời gian",
};

const linkingPrepositions = new Set(["to", "on", "in", "at", "for", "with", "about", "from", "of", "by", "into"]);
const bareTerm = (term: string) => term.replace(/\s+(sth|sb)\b|[….]+$/gu, "").trim();

/**
 * Meaning to pre-fill on a card: a LEWA-written meaning for a known phrase; `"dictionary"` when the
 * dictionary may be used (one word, or a word + preposition such as "listen to"); `null` otherwise,
 * so the learner writes the meaning of the whole phrase instead of getting the first word's meaning.
 */
export function cardMeaning(term: string): string | "dictionary" | null {
  const key = bareTerm(term).toLocaleLowerCase("en");
  if (Object.hasOwn(essayPhraseMeanings, key)) return essayPhraseMeanings[key];
  const listed = [...vocabularyThemes, ...vocabularyGenres].flatMap(group => group.items)
    .find(entry => sameCardFront(bareTerm(entry.term), key));
  if (listed) return listed.meaning;
  const words = key.split(/\s+/u);
  return words.length === 1 || (words.length === 2 && linkingPrepositions.has(words[1])) ? "dictionary" : null;
}

/** A learner sentence is a safe example only when the AI suggested no change inside it. */
export function cleanExample(sentence: string, flagged: readonly string[]): string {
  const text = sentence.trim();
  return flagged.some(original => original.trim() && (text.includes(original.trim()) || original.includes(text))) ? "" : text;
}
