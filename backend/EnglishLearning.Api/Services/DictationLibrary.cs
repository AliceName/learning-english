using System.Text.Json;
using System.Text.RegularExpressions;

namespace EnglishLearning.Api.Services;

public sealed record DictationSentence(string Id, string Text);
public sealed record DictationSet(string Level, int Available, DictationSentence[] Sentences, string Source);

/// <summary>
/// Sentences for dictation, read once from the CEFR-SP practice file already used by Speaking
/// (CC BY-NC-SA 4.0, labels by two raters). Sentences there are tokenised ("do n't", "eat ?"); they are
/// joined back to normal writing before a learner sees them.
/// </summary>
public sealed partial class DictationLibrary(IConfiguration configuration, IWebHostEnvironment environment)
{
    public const string Source = "CEFR-SP / SCoRE — Arase, Uchida & Kajiwara (2022), CC BY-NC-SA 4.0. https://github.com/yukiar/CEFR-SP";
    public static readonly string[] Levels = ["A1", "A2", "B1", "B2", "C1"];
    private readonly Lazy<IReadOnlyDictionary<string, DictationSentence[]>> sentences = new(() => Read(configuration, environment));

    public DictationSet Pick(string level, int count, Random? random = null)
    {
        if (!sentences.Value.TryGetValue(level, out var pool)) return new(level, 0, [], Source);
        var picked = pool.OrderBy(_ => (random ?? Random.Shared).Next()).Take(Math.Clamp(count, 1, 20)).ToArray();
        return new(level, pool.Length, picked, Source);
    }

    public IReadOnlyDictionary<string, int> Counts() => sentences.Value.ToDictionary(pair => pair.Key, pair => pair.Value.Length);

    private static IReadOnlyDictionary<string, DictationSentence[]> Read(IConfiguration configuration, IWebHostEnvironment environment)
    {
        var path = configuration["Dictation:SentencesPath"]
            ?? Path.Combine(environment.ContentRootPath, "../speaking-ai/cefr-practice/courses.json");
        using var document = JsonDocument.Parse(File.ReadAllBytes(Path.GetFullPath(path)));
        var byLevel = new Dictionary<string, List<DictationSentence>>(StringComparer.Ordinal);
        foreach (var course in document.RootElement.EnumerateArray())
        {
            var level = course.GetProperty("level").GetString() ?? "";
            if (!Levels.Contains(level)) continue;
            var list = byLevel.TryGetValue(level, out var existing) ? existing : byLevel[level] = [];
            foreach (var lesson in course.GetProperty("lessons").EnumerateArray())
                foreach (var sentence in lesson.GetProperty("sentences").EnumerateArray())
                    if (sentence.GetString() is { Length: > 0 and <= 300 } raw && Detokenize(raw) is { Length: > 0 } text
                        && !list.Any(item => item.Text == text))
                        list.Add(new($"{level}-{list.Count + 1}", text));
        }
        return byLevel.ToDictionary(pair => pair.Key, pair => pair.Value.ToArray());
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
}
