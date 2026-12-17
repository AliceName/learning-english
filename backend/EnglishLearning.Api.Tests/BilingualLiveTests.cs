using EnglishLearning.Api.Configuration;
using EnglishLearning.Api.Data;
using EnglishLearning.Api.Services;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;
using MongoDB.Driver;
using MongoDB.Bson;
using System.Diagnostics;
using System.Text.Json;

namespace EnglishLearning.Api.Tests;

public sealed class BilingualLiveFactAttribute : FactAttribute
{
    public BilingualLiveFactAttribute()
    {
        if (Environment.GetEnvironmentVariable("ENGLISHLEARNING_RUN_LIVE_BILINGUAL_TEST") != "1")
            Skip = "Opt in to read-only smoke tests against the imported MongoDB dictionary.";
    }
}

public sealed class BilingualLiveTests
{
    [BilingualLiveFact]
    public async Task Imported_dictionary_serves_both_directions_without_http_lookup()
    {
        var settings = new MongoDbSettings
        {
            EnglishVietnameseCollectionName = Environment.GetEnvironmentVariable("MongoDbSettings__EnglishVietnameseCollectionName")!,
            VietnameseEnglishCollectionName = Environment.GetEnvironmentVariable("MongoDbSettings__VietnameseEnglishCollectionName")!
        };
        var database = new MongoClient(Environment.GetEnvironmentVariable("MongoDbSettings__ConnectionString") ?? "mongodb://127.0.0.1:27017")
            .GetDatabase(Environment.GetEnvironmentVariable("MongoDbSettings__DatabaseName") ?? "EnglishLearningDB");
        var service = new BilingualVocabularyService(new BilingualDictionaryStore(database, Options.Create(settings), NullLoggerFactory.Instance));
        var firstTimer = Stopwatch.StartNew();
        var english = await service.LookupAsync("hello", "en-vi", default);
        var firstLookupMs = firstTimer.Elapsed.TotalMilliseconds;
        Assert.Equal("mongodb", english.Source);
        Assert.All(english.Entries.SelectMany(e => e.Meanings).SelectMany(m => m.Definitions), d => Assert.Equal("vi", d.DefinitionLanguage));
        foreach (var word in new[] { "học sinh", "hòa", "hoà", "kỹ", "kĩ" })
        {
            var vietnamese = await service.LookupAsync(word, "vi-en", default);
            Assert.NotEmpty(vietnamese.Entries.SelectMany(e => e.Meanings).SelectMany(m => m.Definitions));
            Assert.All(vietnamese.Entries.SelectMany(e => e.Meanings).SelectMany(m => m.Definitions), d => Assert.Equal("en", d.DefinitionLanguage));
        }
        Assert.NotEmpty((await service.LookupAsync("api", "vi-en", default)).Entries[0].Translations!);
        Assert.Equal("definition_language_unavailable", (await Assert.ThrowsAsync<VocabularyException>(
            () => service.LookupAsync("đi học", "vi-en", default))).Code);
        Assert.Equal("word_not_found", (await Assert.ThrowsAsync<VocabularyException>(
            () => service.LookupAsync("qzxqzxqzx", "vi-en", default))).Code);
        var timings = new List<double>();
        for (var index = 0; index < 30; index++)
        {
            var timer = Stopwatch.StartNew();
            await service.LookupAsync(index % 2 == 0 ? "run" : "hello", "en-vi", default);
            timings.Add(timer.Elapsed.TotalMilliseconds);
        }
        var concurrentTimer = Stopwatch.StartNew();
        await Task.WhenAll(Enumerable.Range(0, 32).Select(_ => service.LookupAsync("run", "en-vi", default)));
        var concurrent32Ms = concurrentTimer.Elapsed.TotalMilliseconds;
        var explain = await database.RunCommandAsync<BsonDocument>(new BsonDocument
        {
            { "explain", new BsonDocument { { "find", settings.EnglishVietnameseCollectionName }, { "filter", new BsonDocument("_id", "en:hello") } } },
            { "verbosity", "executionStats" }
        });
        Assert.Equal(1, explain["executionStats"]["totalDocsExamined"].ToInt32());
        Assert.True(explain["executionStats"]["totalKeysExamined"].ToInt32() <= 1);
        var reportPath = Environment.GetEnvironmentVariable("DICTIONARY_SMOKE_REPORT");
        if (reportPath is not null)
        {
            timings.Sort();
            await File.WriteAllTextAsync(reportPath, JsonSerializer.Serialize(new
            {
                passed = true, checks = new[] { "both directions", "Vietnamese variants", "translation-only", "distinct 404 codes", "32 concurrent lookups", "indexed equality" },
                firstLookupMs, medianMs = timings[15], p95Ms = timings[28], concurrent32Ms,
                documentsExamined = explain["executionStats"]["totalDocsExamined"].ToInt32()
            }, new JsonSerializerOptions { WriteIndented = true }));
        }
    }
}
