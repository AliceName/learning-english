using System.Text.Json;
using System.Net.Http.Json;
using EnglishLearning.Api.Services.AiCourses;
using Microsoft.Extensions.Configuration;
using EnglishLearning.Api.Configuration;
using EnglishLearning.Api.Contracts;
using EnglishLearning.Api.Data;
using EnglishLearning.Api.Services;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;
using MongoDB.Bson;
using MongoDB.Driver;

namespace EnglishLearning.Api.Tests;

internal sealed class DictionaryFixture : IAiVocabularyStore, IDictionaryGemini, IBilingualVocabularyService
{
    public bool Enabled { get; set; }
    public bool FailWrite;
    public bool FailAi;
    public bool Offline;
    public bool Slow;
    public int Calls;
    public int Saves;
    public VocabularyResponse? Original;
    public VocabularyResponse? Stored;
    public TaskCompletionSource? Gate;
    public string Root = Path.Combine(Path.GetTempPath(), "englishlearning-audio-tests-" + Guid.NewGuid().ToString("N"));
    public AiVocabularyQueue Queue(DictionarySettings? settings = null) => new(this, new AudioTestEnvironment { ContentRootPath = Root },
        Options.Create(settings ?? new()), NullLogger<AiVocabularyQueue>.Instance);
    public static VocabularyLookupService Service(MemoryVocabularyRepository repo, FakeDictionaryClient source,
        DictionaryFixture? fixture = null, DictionaryApiSettings? api = null, DictionarySettings? settings = null)
    {
        fixture ??= new();
        return new(repo, source, Options.Create(api ?? new()), TimeProvider.System, new AudioTestEnvironment(),
            NullLogger<VocabularyLookupService>.Instance, fixture, fixture, fixture, fixture.Queue(settings), Options.Create(settings ?? new()));
    }
    public async Task<VocabularyResponse> LookupAsync(string word, string direction, CancellationToken token)
    {
        if (Slow) await Task.Delay(Timeout.Infinite, token);
        if (Offline) throw DictionaryGemini.Unavailable();
        return Original ?? throw DictionaryGemini.Missing();
    }
    public Task<VocabularyResponse?> ReadAsync(string word, string direction, CancellationToken token) =>
        Task.FromResult(Stored?.Word == word && Stored.Direction == direction ? Stored with { Source = "mongodb", IsPersisted = true } : null);
    public int Reports;
    public Task<bool> ReportAsync(string key, CancellationToken token)
    {
        if (Stored is null || key != $"{Stored.Direction}:{Stored.Word}") return Task.FromResult(false);
        Reports++;
        return Task.FromResult(true);
    }
    public Task SaveAsync(BsonDocument doc, CancellationToken token)
    {
        if (FailWrite) throw new TimeoutException();
        Saves++;
        Stored = Value(doc["normalizedWord"].AsString, doc["_id"].AsString[..5]);
        return Task.CompletedTask;
    }
    public async Task<VocabularyResponse> GenerateAsync(string word, string direction, int userId, CancellationToken token)
    {
        Interlocked.Increment(ref Calls);
        if (FailAi) throw DictionaryGemini.Unavailable();
        if (Gate is not null) await Gate.Task.WaitAsync(token);
        return Value(word, direction);
    }
    public static VocabularyResponse Value(string word, string direction) => DictionaryGemini.Parse(JsonSerializer.Serialize(new {
        word, direction, targetLanguage = VocabularyWord.DefinitionLanguage(direction), isValidWord = true,
        entries = new[] { new { partOfSpeech = "verb", definition = direction == "en-vi" ? "đi học" : "go to school" } }
    }), word, direction, DateTime.UtcNow);
}

internal static class VocabularyTestExtensions
{
    public static Task<VocabularyResponse> LookupAsync(this VocabularyLookupService service, string word, CancellationToken token)
        => service.LookupAsync(word, "en-en", 1, token);
}

public sealed class DictionaryFallbackTests
{
    [Fact]
    public async Task Gemini_request_uses_shared_quota_and_preserves_provider_when_reloaded()
    {
        var env = new AudioTestEnvironment { ContentRootPath = new DictionaryFixture().Root };
        try
        {
            var config = new ConfigurationBuilder().AddInMemoryCollection(new Dictionary<string, string?>
                { ["Dictionary:ApiKey"] = "test-dictionary" }).Build();
            var store = new AiCourseStore(config, env);
            var gateway = new AiApiGateway(store, TimeProvider.System, NullLogger<AiApiGateway>.Instance);
            var http = new AudioTestFactory(async (request, ct) =>
            {
                Assert.Equal("generativelanguage.googleapis.com", request.RequestUri!.Host);
                Assert.Equal("test-dictionary", request.Headers.GetValues("x-goog-api-key").Single());
                using var body = JsonDocument.Parse(await request.Content!.ReadAsStringAsync(ct));
                Assert.Equal("application/json", body.RootElement.GetProperty("generationConfig").GetProperty("responseMimeType").GetString());
                var text = JsonSerializer.Serialize(new { word = "api", direction = "en-vi", targetLanguage = "vi",
                    isValidWord = true, entries = new[] { new { partOfSpeech = "noun", definition = "Giao diện lập trình ứng dụng." } } });
                return new HttpResponseMessage(System.Net.HttpStatusCode.OK) { Content = JsonContent.Create(new {
                    candidates = new[] { new { finishReason = "STOP", content = new { parts = new[] { new { text } } } } },
                    usageMetadata = new { totalTokenCount = 185 }
                }) };
            });
            var gemini = new DictionaryGemini(http, config, gateway, Options.Create(new DictionarySettings()), TimeProvider.System);
            Assert.True(gemini.Enabled);
            var value = await gemini.GenerateAsync("api", "en-vi", 7, default);
            Assert.Equal("gemini", value.Provider);
            var response = VocabularyPresentation.Apply(value with { Source = "mongodb" }, new() { Enabled = true });
            Assert.Equal("Gemini AI", response.ProviderAttribution!.Name);
            Assert.False(response.Entries[0].Meanings[0].Definitions[0].DefinitionAudio!.CanPrepare);
            var call = Assert.Single(store.Calls());
            Assert.Equal("dictionary", call.Feature); Assert.Equal(185, call.TotalTokens);
            store.Write(store.PolicyFile, new AiApiPolicy { Enabled = false });
            Assert.Equal(429, (await Assert.ThrowsAsync<VocabularyException>(() =>
                gemini.GenerateAsync("api", "en-vi", 7, default))).StatusCode);
            Assert.Single(store.Calls());
        }
        finally { AudioFixture.RemoveTestRoot(env.ContentRootPath); }
    }

    [Fact]
    public async Task Breaker_pauses_new_ai_calls_without_blocking_original_hits()
    {
        var fixture = new DictionaryFixture { Enabled = true, FailAi = true };
        using var service = DictionaryFixture.Service(new(), new(), fixture);
        foreach (var word in new[] { "one", "two", "three", "four" })
            Assert.Equal(503, (await Assert.ThrowsAsync<VocabularyException>(() => service.LookupAsync(word, "en-vi", 1, default))).StatusCode);
        Assert.Equal(3, fixture.Calls);
        fixture.Original = BilingualFixture.Response();
        Assert.Equal("minhqnd", (await service.LookupAsync("book", "en-vi", 1, default)).Provider);
    }

    [Fact]
    public async Task Fifty_waiters_share_one_call_cache_preserves_provider_and_original_wins()
    {
        var fixture = new DictionaryFixture { Enabled = true, Gate = new(TaskCreationOptions.RunContinuationsAsynchronously) };
        var source = new FakeDictionaryClient();
        using var service = DictionaryFixture.Service(new(), source, fixture);
        var tasks = Enumerable.Range(1, 50).Select(i => service.LookupAsync("đi học", "vi-en", i, default)).ToArray();
        fixture.Gate.SetResult();
        await Task.WhenAll(tasks);
        Assert.Equal(1, fixture.Calls); Assert.Equal(1, fixture.Saves); Assert.Equal(0, source.Calls);
        var cached = await service.LookupAsync("đi học", "vi-en", 1, default);
        Assert.Equal("mongodb", cached.Source); Assert.Equal("gemini", cached.Provider);
        fixture.Original = BilingualFixture.Response();
        Assert.Equal("minhqnd", (await service.LookupAsync("đi học", "vi-en", 1, default)).Provider);
    }

    [Fact]
    public async Task Offline_skips_source_reuses_memory_then_retries_after_restart()
    {
        var fixture = new DictionaryFixture { Enabled = true };
        try
        {
            var source = new FakeDictionaryClient();
            using var service = DictionaryFixture.Service(new() { FailReads = true }, source, fixture);
            var result = await service.LookupAsync("school", default);
            Assert.False(result.IsPersisted); Assert.Equal(0, source.Calls);
            await service.LookupAsync("school", default);
            Assert.Equal(1, fixture.Calls);
            using var restarted = fixture.Queue();
            await restarted.DrainAsync(default); await restarted.DrainAsync(default);
            Assert.Equal(1, fixture.Saves);
        }
        finally { AudioFixture.RemoveTestRoot(fixture.Root); }
    }

    [Fact]
    public async Task Missing_english_uses_external_first_then_ai_and_limits_new_calls()
    {
        var source = new FakeDictionaryClient { Fetch = _ => throw DictionaryGemini.Missing() };
        var fixture = new DictionaryFixture { Enabled = true };
        using var service = DictionaryFixture.Service(new(), source, fixture, settings: new() { CallsPerUserPerMinute = 1 });
        Assert.True(VocabularyWord.TryNormalize("  Ice   CREAM ", "en-en", out var word));
        Assert.Equal("ice cream", word);
        Assert.Equal("gemini", (await service.LookupAsync(word, default)).Provider);
        Assert.Equal(1, source.Calls);
        Assert.Equal(429, (await Assert.ThrowsAsync<VocabularyException>(() => service.LookupAsync("cold", default))).StatusCode);
        Assert.Equal(404, (await Assert.ThrowsAsync<VocabularyException>(() => service.LookupAsync("asdfghjkl", default))).StatusCode);
        Assert.Equal(1, fixture.Calls);
    }

    [Theory]
    [InlineData("not json")]
    [InlineData("""{"isValidWord":true,"word":"api","direction":"en-vi","targetLanguage":"vi","entries":[{"partOfSpeech":"noun","definition":"An English definition"}]}""")]
    [InlineData("""{"isValidWord":true,"word":"api","direction":"en-vi","targetLanguage":"en","entries":[]}""")]
    [InlineData("""{"isValidWord":true,"word":"api","direction":"en-vi","targetLanguage":"vi","entries":[]}""")]
    public void Reject_invalid_output(string json) =>
        Assert.Throws<VocabularyException>(() => DictionaryGemini.Parse(json, "api", "en-vi", DateTime.UtcNow));

    [Fact]
    public async Task Slow_mongo_or_failed_write_defers_persistence()
    {
        var fixture = new DictionaryFixture { Enabled = true, Slow = true };
        try
        {
            using var service = DictionaryFixture.Service(new(), new(), fixture, settings: new() { MongoTimeoutSeconds = 1 });
            var first = await service.LookupAsync("đi học", "vi-en", 1, default);
            Assert.False(first.IsPersisted);
            fixture.Slow = false;
            fixture.FailWrite = true;
            Assert.False((await service.LookupAsync("đi chơi", "vi-en", 1, default)).IsPersisted);
            fixture.Offline = true;
            Assert.Equal("gemini", (await service.LookupAsync("đi học", "vi-en", 2, default)).Provider);
            Assert.Equal(2, fixture.Calls);
            fixture.FailWrite = false;
            using var queue = fixture.Queue();
            await queue.DrainAsync(default);
            Assert.Equal(2, fixture.Saves);
        }
        finally { AudioFixture.RemoveTestRoot(fixture.Root); }
    }

    [Fact]
    public async Task External_deadline_falls_back_and_ai_timeout_is_not_saved()
    {
        var fixture = new DictionaryFixture { Enabled = true };
        var source = new FakeDictionaryClient { Fetch = async ct => { await Task.Delay(Timeout.Infinite, ct); return VocabularyFixture.Payload(); } };
        using var service = DictionaryFixture.Service(new(), source, fixture,
            settings: new() { ExternalApiTimeoutSeconds = 1, GeminiTimeoutSeconds = 1 });
        Assert.Equal("gemini", (await service.LookupAsync("school", default)).Provider);
        fixture.Gate = new();
        Assert.Equal(504, (await Assert.ThrowsAsync<VocabularyException>(() => service.LookupAsync("học sinh", "vi-en", 1, default))).StatusCode);
        Assert.Equal(1, fixture.Saves);
    }

    [Fact]
    public async Task Cancel_last_waiter_does_not_invoke_ai()
    {
        var fixture = new DictionaryFixture { Enabled = true };
        var source = new FakeDictionaryClient { Fetch = async ct => { await Task.Delay(Timeout.Infinite, ct); return VocabularyFixture.Payload(); } };
        using var service = DictionaryFixture.Service(new(), source, fixture);
        using var cancel = new CancellationTokenSource();
        var request = service.LookupAsync("world", cancel.Token);
        cancel.Cancel();
        await Assert.ThrowsAnyAsync<OperationCanceledException>(() => request);
        Assert.Equal(0, fixture.Calls);
    }

    [Fact]
    public async Task Upload_can_be_offline_while_valid_recording_is_playable()
    {
        var remote = new DictionaryAudioStorage(Options.Create(new DictionaryAudioSettings()), new AudioTestEnvironment());
        using var storage = new BufferedDictionaryAudio(remote, Options.Create(new DictionaryAudioSettings()), NullLogger<BufferedDictionaryAudio>.Instance);
        var audio = AudioFixture.Audio();
        var saved = await storage.StoreAsync("key", audio, default);
        Assert.Equal(saved, await storage.FindAsync("key", default));
        await using var play = await storage.OpenAsync(saved, null, default);
        Assert.Equal(audio.Bytes, ((MemoryStream)play.Body).ToArray());
    }

    [Fact]
    public async Task Local_mongo_round_trip_preserves_verified_entries_and_hides_disabled_items()
    {
        if (Environment.GetEnvironmentVariable("LEWA_TEST_AI_MONGO") != "1") return;
        var db = new MongoClient("mongodb://127.0.0.1:27017").GetDatabase("EnglishLearningDictionaryTests");
        var name = "ai_test_" + Guid.NewGuid().ToString("N");
        var store = new AiVocabularyStore(db, Options.Create(new DictionarySettings { AiCollectionName = name }));
        await store.InitializeAsync(default);
        try
        {
            await store.InitializeAsync(default);
            var doc = AiVocabularyStore.Document(DictionaryFixture.Value("đi học", "vi-en"), "test");
            await store.SaveAsync(doc, default);
            var result = await store.ReadAsync("đi học", "vi-en", default);
            Assert.Equal("go to school", result!.Entries[0].Meanings[0].Definitions[0].Definition);
            Assert.True(await store.ReportAsync("vi-en:đi học", default));
            var collection = db.GetCollection<BsonDocument>(name);
            var id = new BsonDocument("_id", doc["_id"]);
            await collection.UpdateOneAsync(id, Builders<BsonDocument>.Update.Set("isVerified", true).Set("isActive", false));
            await store.SaveAsync(doc, default);
            var saved = await collection.Find(id).SingleAsync();
            Assert.True(saved["isVerified"].AsBoolean); Assert.Equal(1, saved["reportCount"].AsInt32);
            await Assert.ThrowsAsync<VocabularyException>(() => store.ReadAsync("đi học", "vi-en", default));
            doc["_id"] = "en-vi:wrong";
            await Assert.ThrowsAsync<MongoWriteException>(() => store.SaveAsync(doc, default));
        }
        finally { await db.DropCollectionAsync(name); }
    }
}
