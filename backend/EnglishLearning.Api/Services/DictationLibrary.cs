using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace EnglishLearning.Api.Services;

/// <summary>A dictation sentence. <c>Id</c> is the lowercase hex SHA-256 of <c>Text</c>, stable across file reorders.</summary>
public sealed record DictationSentence(string Id, string Text, string[] Voices);
public sealed record DictationSet(string Level, int Available, DictationSentence[] Sentences, string Source);
public sealed record DictationEntry(string Id, string Level, string Text, byte[] Hash);

/// <summary>
/// Sentences for dictation, read once from the CEFR-SP practice file already used by Speaking
/// (CC BY-NC-SA 4.0, labels by two raters). Sentences there are tokenised ("do n't", "eat ?"); they are
/// joined back to normal writing before a learner sees them.
/// </summary>
public sealed partial class DictationLibrary(IConfiguration configuration, IWebHostEnvironment environment)
{
    public const string Source = "CEFR-SP / SCoRE — Arase, Uchida & Kajiwara (2022), CC BY-NC-SA 4.0. https://github.com/yukiar/CEFR-SP";
    public static readonly string[] Levels = ["A1", "A2", "B1", "B2", "C1"];
    private readonly Lazy<Library> data = new(() => Read(configuration, environment));

    private sealed record Library(IReadOnlyDictionary<string, DictationEntry[]> ByLevel, IReadOnlyDictionary<string, DictationEntry> ById);

    /// <summary>
    /// Up to <paramref name="count"/> sentences of a level. Lower <paramref name="rank"/> comes first (for example
    /// never tried, then not yet perfect, then perfect); order inside a rank is random.
    /// </summary>
    public IReadOnlyList<DictationEntry> Pick(string level, int count, Func<DictationEntry, int>? rank = null, Random? random = null)
    {
        if (!data.Value.ByLevel.TryGetValue(level, out var pool)) return [];
        var shuffle = random ?? Random.Shared;
        return pool.Select(entry => (entry, rank: rank?.Invoke(entry) ?? 0, order: shuffle.Next()))
            .OrderBy(item => item.rank).ThenBy(item => item.order).Take(Math.Clamp(count, 1, 20)).Select(item => item.entry).ToArray();
    }

    public int Available(string level) => data.Value.ByLevel.TryGetValue(level, out var pool) ? pool.Length : 0;

    public DictationEntry? Find(string id) => data.Value.ById.GetValueOrDefault(id);

    public IEnumerable<DictationEntry> All() => Levels.SelectMany(level => data.Value.ByLevel.GetValueOrDefault(level) ?? []);

    public IReadOnlyDictionary<string, int> Counts() => data.Value.ByLevel.ToDictionary(pair => pair.Key, pair => pair.Value.Length);

    public static byte[] Hash(string text) => SHA256.HashData(Encoding.UTF8.GetBytes(text));

    /// <summary>Word count as the learner page counts it: whitespace-separated, outer punctuation removed ("didn't" is one word).</summary>
    public static int WordCount(string text) => text
        .Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries).Count(word => OuterPunctuation().Replace(word, "").Length > 0);

    private static Library Read(IConfiguration configuration, IWebHostEnvironment environment)
    {
        var path = configuration["Dictation:SentencesPath"]
            ?? Path.Combine(environment.ContentRootPath, "../speaking-ai/cefr-practice/courses.json");
        using var document = JsonDocument.Parse(File.ReadAllBytes(Path.GetFullPath(path)));
        var byLevel = new Dictionary<string, List<DictationEntry>>(StringComparer.Ordinal);
        var byId = new Dictionary<string, DictationEntry>(StringComparer.Ordinal);
        foreach (var course in document.RootElement.EnumerateArray())
        {
            var level = course.GetProperty("level").GetString() ?? "";
            if (!Levels.Contains(level)) continue;
            var list = byLevel.TryGetValue(level, out var existing) ? existing : byLevel[level] = [];
            foreach (var lesson in course.GetProperty("lessons").EnumerateArray())
                foreach (var sentence in lesson.GetProperty("sentences").EnumerateArray())
                    if (sentence.GetString() is { Length: > 0 and <= 300 } raw && Detokenize(raw) is { Length: > 0 } text
                        && WordCount(text) is > 0 and <= 100)
                    {
                        var hash = Hash(text);
                        var entry = new DictationEntry(Convert.ToHexStringLower(hash), level, text, hash);
                        // The same sentence under two levels keeps its first level, so an attempt maps to exactly one level.
                        if (byId.TryAdd(entry.Id, entry)) list.Add(entry);
                    }
        }
        return new(byLevel.ToDictionary(pair => pair.Key, pair => (DictationEntry[])[.. pair.Value]), byId);
    }

    /// <summary>"Roy did n't like his girlfriend 's meals ." → "Roy didn't like his girlfriend's meals."</summary>
    public static string Detokenize(string text)
    {
        var joined = SpaceBeforeAttached().Replace(text.Trim(), "$1");
        joined = SpacedHyphen().Replace(joined, "$1-$2");
        return MultipleSpaces().Replace(joined, " ").Trim();
    }

    [GeneratedRegex(@"\s+(n't|'s|'re|'ll|'ve|'d|'m|[.,?!;:])", RegexOptions.CultureInvariant)]
    private static partial Regex SpaceBeforeAttached();
    [GeneratedRegex(@"(\w) - (\w)", RegexOptions.CultureInvariant)]
    private static partial Regex SpacedHyphen();
    [GeneratedRegex(@"\s{2,}", RegexOptions.CultureInvariant)]
    private static partial Regex MultipleSpaces();
    [GeneratedRegex(@"^[^\p{L}\p{N}]+|[^\p{L}\p{N}]+$", RegexOptions.CultureInvariant)]
    private static partial Regex OuterPunctuation();
}
