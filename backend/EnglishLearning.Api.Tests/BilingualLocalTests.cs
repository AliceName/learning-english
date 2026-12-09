using EnglishLearning.Api.Data;
using EnglishLearning.Api.Documents;
using EnglishLearning.Api.Services;
using MongoDB.Bson;

namespace EnglishLearning.Api.Tests;

public sealed class BilingualLocalTests
{
    private sealed class Store : IBilingualDictionaryStore
    {
        public bool Ready = true;
        public readonly Dictionary<string, VocabularyEntryDocument> Entries = new();
        public Task EnsureReadyAsync(CancellationToken token) => Ready ? Task.CompletedTask
            : throw new InvalidOperationException("Dataset unavailable.");
        public Task<VocabularyEntryDocument?> FindAsync(string word, string direction, CancellationToken token) =>
            Task.FromResult(Entries.GetValueOrDefault(word));
    }

    private static VocabularyEntryDocument Entry(string word, string direction, string? definition = null, string? translation = null)
    {
        var target = VocabularyWord.DefinitionLanguage(direction);
        var meanings = new BsonArray();
        if (definition is not null) meanings.Add(new BsonDocument
        {
            { "partOfSpeech", "Danh từ" }, { "definitions", new BsonArray { new BsonDocument
            {
                { "definition", definition }, { "definitionLanguage", target },
                { "sourceMetadata", new BsonDocument("provider", "minhqnd") }
            } } }
        });
        var translations = new BsonArray();
        if (translation is not null) translations.Add(new BsonDocument { { "language", target }, { "text", translation } });
        var payload = VocabularyPayload.FromBson(new BsonArray { new BsonDocument
        {
            { "word", word }, { "meanings", meanings }, { "translations", translations }
        } }, true);
        return new(word, payload, DateTime.UnixEpoch, direction);
    }

    [Fact]
    public async Task Existing_word_without_target_still_tries_variants_before_translations()
    {
        var store = new Store();
        store.Entries["hòa"] = Entry("hòa", "vi-en", translation: "harmony");
        store.Entries["hoà"] = Entry("hoà", "vi-en", "peaceful");
        var result = await new BilingualVocabularyService(store).LookupAsync("hòa", "vi-en", default);
        Assert.Equal("hoà", result.Word);
        Assert.Equal("peaceful", result.Entries[0].Meanings[0].Definitions[0].Definition);
        Assert.Equal("mongodb", result.Source);
        Assert.True(result.IsPersisted);
    }

    [Fact]
    public async Task Translation_only_round_trips_and_missing_target_has_distinct_error()
    {
        var store = new Store();
        var entry = Entry("api", "vi-en", translation: "application programming interface");
        store.Entries["api"] = VocabularyEntryDocument.Read(entry.ToBson(), entry.Id, "vi-en")!;
        store.Entries["đi học"] = Entry("đi học", "vi-en");
        var service = new BilingualVocabularyService(store);
        Assert.Equal("application programming interface", (await service.LookupAsync("api", "vi-en", default)).Entries[0].Translations![0].Text);
        Assert.Equal("definition_language_unavailable", (await Assert.ThrowsAsync<VocabularyException>(
            () => service.LookupAsync("đi học", "vi-en", default))).Code);
        Assert.Equal("word_not_found", (await Assert.ThrowsAsync<VocabularyException>(
            () => service.LookupAsync("qzxqzx", "vi-en", default))).Code);
        store.Ready = false;
        Assert.Equal(503, (await Assert.ThrowsAsync<VocabularyException>(() => service.LookupAsync("api", "vi-en", default))).StatusCode);
    }

    [Fact]
    public void English_reader_still_rejects_empty_meanings_and_bilingual_reader_rejects_wrong_translation_language()
    {
        var entry = Entry("api", "vi-en", translation: "API");
        Assert.Throws<FormatException>(() => VocabularyPayload.FromBson(entry.Payload.RawEntries));
        var bson = entry.ToBson();
        bson["entries"][0]["translations"][0]["language"] = "vi";
        Assert.Null(VocabularyEntryDocument.Read(bson, entry.Id, "vi-en"));
    }

    [Theory]
    [InlineData("kỹ", "kĩ")]
    [InlineData("hòa", "hoà")]
    [InlineData("hoà", "hòa")]
    public void Vietnamese_variants_are_bounded_and_never_applied_to_english(string word, string variant)
    {
        Assert.Contains(variant, VietnameseLookupCandidates.For(word, "vi-en"));
        Assert.Equal(new[] { word }, VietnameseLookupCandidates.For(word, "en-vi"));
    }
}
