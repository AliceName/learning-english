using System.Text.Json;
using EnglishLearning.Api.Contracts;

namespace EnglishLearning.Api.Services;

// Versioned editorial content, separate from imported dictionaries and from generated entries.
public sealed class VocabularySupplement
{
    private sealed record Item(string Direction, string Word, string PartOfSpeech, string Definition,
        string Example, string? Replaces);
    private readonly Dictionary<(string, string), Item> entries = new();

    public VocabularySupplement()
    {
        using var stream = typeof(VocabularySupplement).Assembly.GetManifestResourceStream("Vocabulary.Supplement.json")
            ?? throw new InvalidOperationException("Missing vocabulary supplement.");
        foreach (var item in JsonSerializer.Deserialize<Item[]>(stream, JsonSerializerOptions.Web)!)
        {
            if (!VocabularyWord.TryNormalize(item.Word, item.Direction, out var normalized) ||
                string.IsNullOrWhiteSpace(item.Definition) || string.IsNullOrWhiteSpace(item.PartOfSpeech))
                throw new InvalidDataException("Invalid vocabulary supplement.");
            entries.Add((item.Direction, normalized), item);
        }
    }

    public VocabularyResponse? Find(string word, string direction, DateTime now, VocabularyResponse? original = null)
    {
        if (!entries.TryGetValue((direction, word), out var item)) return original;
        if (original is not null)
        {
            // A correction applies only to a specific stale definition. Preserve new or additional senses.
            if (item.Replaces is null || original.Entries.Length != 1 ||
                !original.Entries[0].Meanings.SelectMany(m => m.Definitions).Select(d => d.Definition.Trim())
                    .SequenceEqual([item.Replaces])) return original;
        }
        var language = VocabularyWord.DefinitionLanguage(direction);
        var meaning = new DictionaryMeaning(item.PartOfSpeech, [new(item.Definition, item.Example, [], [], language)], [], []);
        var entry = original is null
            ? new DictionaryEntryResponse(item.Word, null, null, [], [meaning], null, [], null)
            : original.Entries[0] with { Meanings = [meaning] };
        return new(word, VocabularyWord.Language(direction), "lewa", true, now, [entry], direction, language, "lewa");
    }
}
