using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace EnglishLearning.Api.Services;

public sealed record SbToken(string Text, string Pos, string? Ipa);
public sealed record SbChunk(string En, string Vi, string Role);
public sealed record SbWord(string En, string Vi, string Pos, string? Ipa);
public sealed record SbSentence(string En, string Vi, string[] Accepted, SbToken[] Tokens, SbChunk[] Chunks, SbWord[] Words, string Note);
public sealed record SbLesson(string PointKey, string Level, string Key, string Title, string Summary, bool Review, string Status, string? ReviewedBy, SbSentence[] Sentences);
public sealed record SbPoint(string Key, string Title, string Level, SbLesson[] Lessons);

/// <summary>
/// One practice item of a lesson at a difficulty. <c>Id</c> identifies the item at that place (attempts are stored per
/// item in DictationAttempts); <c>AudioId</c> is the SHA-256 of the spoken text, shared with dictation audio.
/// </summary>
public sealed record SbItem(string Id, byte[] Hash, string AudioId, byte[] AudioHash, string PointKey, string LessonKey, string Level,
    string Difficulty, int Index, string Tier, string Prompt, string Answer, string[] Answers, SbSentence Sentence, SbWord? Word, SbChunk? Chunk);

public sealed record SbGrade(int Correct, int Total, bool Perfect, string Answer);

/// <summary>
/// "Gõ câu theo ngữ pháp": lessons planned in backend/course-data/sentence-builder/plan.json and written as
/// &lt;point&gt;/&lt;lesson&gt;.json by backend/scripts/sentence_builder.py (validated there; re-checked here).
/// Only lessons a person approved are served, unless SentenceBuilder:IncludeDrafts is true (default in Development).
/// </summary>
public sealed class SentenceBuilderLibrary(IConfiguration configuration, IWebHostEnvironment environment, IpaTranscriber ipa,
    ILogger<SentenceBuilderLibrary> logger)
{
    public static readonly string[] Difficulties = ["basic", "intermediate", "advanced"];
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web);
    private readonly Lazy<Catalog> data = new(() => Load(configuration, environment, ipa, logger));

    private sealed record Catalog(SbPoint[] Points, IReadOnlyDictionary<string, SbItem> Items, IReadOnlyDictionary<string, (string Text, string Level)> Audio);

    public IReadOnlyList<SbPoint> Points => data.Value.Points;

    public SbPoint? Point(string key) => data.Value.Points.FirstOrDefault(point => point.Key == key);

    public SbItem? Item(string id) => data.Value.Items.GetValueOrDefault(id);

    /// <summary>Spoken texts with their level, keyed by audio id (hex SHA-256 of the text), for the audio import.</summary>
    public IReadOnlyDictionary<string, (string Text, string Level)> AudioTexts => data.Value.Audio;

    public static string Hex(byte[] hash) => Convert.ToHexStringLower(hash);

    /// <summary>
    /// basic: for each sentence its new key words, then its chunks of two or more words, then the sentence · intermediate: new words, then the
    /// sentence · advanced: sentences only. A word already practised earlier in the lesson is not repeated.
    /// </summary>
    public static IReadOnlyList<SbItem> Items(SbLesson lesson, string difficulty)
    {
        var items = new List<SbItem>();
        var seenWords = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        for (var s = 0; s < lesson.Sentences.Length; s++)
        {
            var sentence = lesson.Sentences[s];
            if (difficulty != "advanced")
                foreach (var word in sentence.Words.Where(word => seenWords.Add(word.En)))
                    items.Add(Make(lesson, difficulty, items.Count, s, "word", word.Vi, word.En, [word.En], sentence, word, null));
            if (difficulty == "basic") // a one-word chunk ("I") is shown in the breakdown but is not worth its own item
                foreach (var chunk in sentence.Chunks.Where(chunk => Words(chunk.En).Length > 1))
                    items.Add(Make(lesson, difficulty, items.Count, s, "chunk", chunk.Vi, chunk.En, [chunk.En], sentence, null, chunk));
            items.Add(Make(lesson, difficulty, items.Count, s, "sentence", sentence.Vi, sentence.En, [sentence.En, .. sentence.Accepted], sentence, null, null));
        }
        return items;
    }

    private static SbItem Make(SbLesson lesson, string difficulty, int position, int index, string tier, string prompt, string answer, string[] answers,
        SbSentence sentence, SbWord? word, SbChunk? chunk)
    {
        var hash = SHA256.HashData(Encoding.UTF8.GetBytes($"sb|{lesson.PointKey}|{lesson.Key}|{difficulty}|{index}|{tier}|{answer}"));
        var audio = DictationLibrary.Hash(answer);
        return new(Hex(hash), hash, Hex(audio), audio, lesson.PointKey, lesson.Key, lesson.Level, difficulty, position, tier, prompt, answer,
            answers, sentence, word, chunk);
    }

    /// <summary>Word-level check against the closest accepted answer; case and outer punctuation are ignored.</summary>
    public static SbGrade Grade(SbItem item, string typed)
    {
        var input = Words(typed);
        SbGrade? best = null;
        foreach (var answer in item.Answers)
        {
            var target = Words(answer);
            var correct = CommonWords(target, input);
            var perfect = correct == target.Length && input.Length == target.Length;
            var grade = new SbGrade(correct, target.Length, perfect, answer);
            if (best is null || perfect && !best.Perfect || perfect == best.Perfect &&
                (double)correct / target.Length > (double)best.Correct / best.Total) best = grade;
        }
        return best!;
    }

    public static string[] Words(string text) => text.Replace('’', '\'').Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries)
        .Select(word => word.Trim().TrimStart(Punctuation).TrimEnd(Punctuation)).Where(word => word.Length > 0).ToArray();

    private static readonly char[] Punctuation = ".,!?;:\"()[]{}-—–…'".ToCharArray();

    private static int CommonWords(string[] target, string[] input)
    {
        var table = new int[target.Length + 1, input.Length + 1];
        for (var i = target.Length - 1; i >= 0; i--)
            for (var j = input.Length - 1; j >= 0; j--)
                table[i, j] = string.Equals(target[i], input[j], StringComparison.OrdinalIgnoreCase)
                    ? table[i + 1, j + 1] + 1 : Math.Max(table[i + 1, j], table[i, j + 1]);
        return table[0, 0];
    }

    // ------------------------------------------------------------------ loading

    private sealed record PlanFile(PlanPoint[] Points);
    private sealed record PlanPoint(string Point, PlanLesson[] Lessons);
    private sealed record PlanLesson(string Key, string Title, string Summary, bool Review);
    private sealed record GrammarFilePoint(string Key, string Level, string Title);
    private sealed record LessonFile(string Point, string Lesson, string Status, string? ReviewedBy, SentenceFile[] Sentences);
    private sealed record SentenceFile(string En, string Vi, string[]? Accepted, string[][] Tokens, ChunkFile[] Chunks, WordFile[] Words, string Note);
    private sealed record ChunkFile(string En, string Vi, string Role);
    private sealed record WordFile(string En, string Vi, string Pos);

    private static Catalog Load(IConfiguration configuration, IWebHostEnvironment environment, IpaTranscriber ipa, ILogger logger)
    {
        var root = Path.GetFullPath(configuration["SentenceBuilder:Root"]
            ?? Path.Combine(environment.ContentRootPath, "../course-data/sentence-builder"));
        var includeDrafts = configuration.GetValue("SentenceBuilder:IncludeDrafts", environment.IsDevelopment());
        var planPath = Path.Combine(root, "plan.json");
        if (!File.Exists(planPath)) return new([], new Dictionary<string, SbItem>(), new Dictionary<string, (string, string)>());
        var plan = JsonSerializer.Deserialize<PlanFile>(File.ReadAllBytes(planPath), Json) ?? throw new InvalidDataException("plan.json is empty.");
        var grammar = Directory.GetFiles(Path.GetDirectoryName(root)!, "grammar-library-*.json")
            .SelectMany(file => JsonSerializer.Deserialize<GrammarFilePoint[]>(File.ReadAllBytes(file), Json) ?? [])
            .ToDictionary(point => point.Key, StringComparer.Ordinal);
        var points = new List<SbPoint>();
        var items = new Dictionary<string, SbItem>(StringComparer.Ordinal);
        var audio = new Dictionary<string, (string, string)>(StringComparer.Ordinal);
        string? Ipa(string word)
        {
            // Homographs (live /lɪv/ vs /laɪv/, read, record) have several dictionary pronunciations and the word alone
            // cannot tell which one is meant, so their IPA is left out rather than guessed.
            try { return ipa.Transcribe(word) is { UnknownWords.Count: 0, Alternatives.Count: 0, Ipa: { Length: > 0 } value } ? value.Trim('/') : null; }
            catch (ArgumentException) { return null; }
        }
        foreach (var planned in plan.Points)
        {
            if (!grammar.TryGetValue(planned.Point, out var info)) continue;
            var lessons = new List<SbLesson>();
            foreach (var lesson in planned.Lessons)
            {
                var path = Path.Combine(root, planned.Point, lesson.Key + ".json");
                if (!File.Exists(path)) continue;
                LessonFile? file;
                try { file = JsonSerializer.Deserialize<LessonFile>(File.ReadAllBytes(path), Json); }
                catch (JsonException error) { logger.LogWarning("Skipping {Path}: {Error}", path, error.Message); continue; }
                if (file is null || file.Point != planned.Point || file.Lesson != lesson.Key) continue;
                if (file.Status != "approved" && !(includeDrafts && file.Status == "draft")) continue;
                var sentences = new List<SbSentence>();
                foreach (var sentence in file.Sentences ?? [])
                {
                    var words = Words(sentence.En);
                    if (sentence.Tokens is null || sentence.Tokens.Length != words.Length || sentence.Tokens.Any(token => token.Length != 2)
                        || sentence.Chunks is null || sentence.Words is null) continue; // the script rejects these; never crash on a hand edit
                    sentences.Add(new(sentence.En, sentence.Vi, sentence.Accepted ?? [],
                        [.. sentence.Tokens.Select(token => new SbToken(token[0], token[1], Ipa(token[0])))],
                        [.. sentence.Chunks.Select(chunk => new SbChunk(chunk.En, chunk.Vi, chunk.Role))],
                        [.. sentence.Words.Select(word => new SbWord(word.En, word.Vi, word.Pos, Ipa(word.En)))], sentence.Note));
                }
                if (sentences.Count == 0) continue;
                var built = new SbLesson(planned.Point, info.Level, lesson.Key, lesson.Title, lesson.Summary, lesson.Review, file.Status, file.ReviewedBy, [.. sentences]);
                lessons.Add(built);
                foreach (var difficulty in Difficulties)
                    foreach (var item in Items(built, difficulty))
                    {
                        items.TryAdd(item.Id, item);
                        audio.TryAdd(item.AudioId, (item.Answer, info.Level));
                    }
            }
            if (lessons.Count > 0) points.Add(new(planned.Point, info.Title, info.Level, [.. lessons]));
        }
        return new([.. points], items, audio);
    }
}
