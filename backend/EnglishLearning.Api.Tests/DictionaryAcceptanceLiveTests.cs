using System.Diagnostics;
using System.IdentityModel.Tokens.Jwt;
using System.Net.Http.Json;
using System.Security.Claims;
using System.Text;
using System.Text.Json;
using EnglishLearning.Api.Configuration;
using EnglishLearning.Api.Contracts;
using EnglishLearning.Api.Data;
using EnglishLearning.Api.Entities;
using EnglishLearning.Api.Services;
using EnglishLearning.Api.Services.AiCourses;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;
using Microsoft.Extensions.Options;
using Microsoft.IdentityModel.Tokens;
using MongoDB.Driver;

namespace EnglishLearning.Api.Tests;

public sealed class LiveDictionaryAcceptanceAttribute : FactAttribute
{
    public LiveDictionaryAcceptanceAttribute()
    {
        if (Environment.GetEnvironmentVariable("LEWA_RUN_LIVE_DICTIONARY") != "1")
            Skip = "Opt in only: uses configured Gemini quota and local MongoDB.";
    }
}

public class DictionaryAcceptanceLiveTests
{
    [LiveDictionaryAcceptance]
    public async Task Original_inputs_through_authenticated_dictionary_api()
    {
        var report = Environment.GetEnvironmentVariable("LEWA_LIVE_REPORT") ?? throw new InvalidOperationException("Set LEWA_LIVE_REPORT.");
        var name = "live_ai_" + Guid.NewGuid().ToString("N");
        using var mongo = new MongoClient("mongodb://127.0.0.1:27017");
        var db = mongo.GetDatabase("EnglishLearningDictionaryTests");
        var ai = new AiVocabularyStore(db, Options.Create(new DictionarySettings { AiCollectionName = name }));
        var testUser = Random.Shared.Next(1900000000, 2000000000);
        var calls = new List<object>();
        var rows = new List<object>();
        var audio = new List<object>();
        var mediaOnly = Environment.GetEnvironmentVariable("LEWA_LIVE_MEDIA_ONLY") == "1";
        var started = DateTimeOffset.UtcNow;
        var passed = true;
        await ai.InitializeAsync(default);
        try
        {
            await using var factory = new WebApplicationFactory<Program>().WithWebHostBuilder(builder => builder
                .UseEnvironment("Development")
                .ConfigureAppConfiguration((_, config) => config.AddInMemoryCollection(new Dictionary<string,string?> {
                    ["Jwt:SigningKey"] = TestJwt.SigningKey, ["ConnectionStrings:DefaultConnection"] = "test-only",
                    ["WritingAi:AutoStart"] = "false", ["CourseGeneration:WorkerEnabled"] = "false",
                    ["MongoDbSettings:ConnectionString"] = "mongodb://127.0.0.1:27017"
                })).ConfigureServices(services =>
                {
                    services.RemoveAll<EnglishLearningDbContext>();
                    services.AddScoped(_ => new EnglishLearningDbContext(new DbContextOptionsBuilder<EnglishLearningDbContext>()
                        .UseInMemoryDatabase(name).Options));
                    services.AddSingleton<IAiVocabularyStore>(ai);
                }));
            using var client = factory.CreateClient();
            using (var scope = factory.Services.CreateScope())
            {
                var account = scope.ServiceProvider.GetRequiredService<EnglishLearningDbContext>();
                account.Users.Add(new User { UserId = testUser, Email = "acceptance@example.test", FullName = "Acceptance", PasswordHash = "test" });
                await account.SaveChangesAsync();
            }
            var jwt = new JwtSecurityToken("EnglishLearning.Api", "EnglishLearning.Web",
                [new Claim(JwtRegisteredClaimNames.Sub, testUser.ToString())], expires: DateTime.UtcNow.AddMinutes(5),
                signingCredentials: new SigningCredentials(new SymmetricSecurityKey(Encoding.UTF8.GetBytes(TestJwt.SigningKey)), SecurityAlgorithms.HmacSha256));
            client.DefaultRequestHeaders.Authorization = new("Bearer", new JwtSecurityTokenHandler().WriteToken(jwt));
            var usage = factory.Services.GetRequiredService<AiCourseStore>();
            var enabled = factory.Services.GetRequiredService<IDictionaryGemini>().Enabled;
            var settings = factory.Services.GetRequiredService<IOptions<MongoDbSettings>>().Value;
            var original = factory.Services.GetRequiredService<IBilingualVocabularyService>();
            AiApiCall[] Current() => usage.Calls().Where(c => c.UserId == testUser && c.Feature == "dictionary" && c.StartedAt >= started).ToArray();
            // Probe the provider separately so a local dictionary hit cannot pass a connectivity check.
            if (Environment.GetEnvironmentVariable("LEWA_LIVE_GEMINI_PROBE") == "1")
            {
                using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(30));
                try
                {
                    Assert.True(enabled);
                    var generated = await factory.Services.GetRequiredService<IDictionaryGemini>()
                        .GenerateAsync("đi học", "vi-en", testUser, timeout.Token);
                    Assert.Equal("gemini", generated.Provider);
                    Assert.NotEmpty(generated.Entries);
                }
                catch (VocabularyException error)
                {
                    throw new InvalidOperationException($"Gemini probe failed: {error.Code} ({error.StatusCode})");
                }
                return;
            }
            async Task<bool> Check(string word, string direction, int expected, bool repeat = false)
            {
                var before = Current().Length;
                var raw = "input-validation";
                if (direction == "en-en" && expected == 200)
                    raw = await factory.Services.GetRequiredService<IVocabularyRepository>().FindAsync("en:" + word, default) is null ? "absent" : "definitions";
                else if (expected == 200)
                {
                    try
                    {
                        var entry = await original.LookupAsync(word, direction, default);
                        raw = entry.Entries.Any(x => x.Meanings.Length > 0) ? "definitions" : "translations";
                    }
                    catch (VocabularyException e) { raw = e.Code; }
                }
                var timer = Stopwatch.StartNew();
                using var response = await client.GetAsync("/api/v1/vocabulary?direction=" + direction + "&word=" + Uri.EscapeDataString(word));
                timer.Stop();
                var status = (int)response.StatusCode;
                var delta = Current().Length - before;
                VocabularyResponse? value = null;
                string? error = null;
                if (response.IsSuccessStatusCode) value = await response.Content.ReadFromJsonAsync<VocabularyResponse>();
                else
                {
                    using var problem = JsonDocument.Parse(await response.Content.ReadAsStringAsync());
                    if (problem.RootElement.TryGetProperty("title", out var title)) error = title.GetString();
                }
                var meanings = value?.Entries.SelectMany(e => e.Meanings).SelectMany(m => m.Definitions).Select(d => d.Definition)
                    .Concat(value.Entries.SelectMany(e => e.Translations ?? []).Select(t => t.Text)).Take(4).ToArray() ?? [];
                var correct = (word, direction) switch
                {
                    ("api", "en-en" or "vi-en") => meanings.Any(m => m.Contains("application programming interface", StringComparison.OrdinalIgnoreCase)),
                    ("api", "en-vi") => meanings.Any(m => m.Contains("giao diện lập trình ứng dụng", StringComparison.OrdinalIgnoreCase)),
                    ("đi học", "vi-en") => meanings.Any(m => m.Contains("go to school", StringComparison.OrdinalIgnoreCase)),
                    _ => true
                };
                var ok = correct && status == expected && (expected == 400 ? delta == 0 && !string.IsNullOrWhiteSpace(error)
                    : meanings.Length > 0 && value?.Direction == direction && (value.Provider != "gemini" || value.IsPersisted)
                      && (!repeat || (value.Source is "mongodb" or "lewa") && delta == 0));
                rows.Add(new { input = word, direction, original = raw, repeat, status, error, value?.Source, value?.Provider,
                    value?.IsPersisted, meanings, ms = timer.ElapsedMilliseconds, geminiCalls = delta, ok });
                passed &= ok;
                return ok;
            }
            if (!mediaOnly)
            {
                foreach (var invalid in new[] { "", "   ", "@#$%^", new string('a', 101), "hello--world" })
                    await Check(invalid, "en-en", 400);
                foreach (var (word, direction) in new[] { ("api", "vi-en"), ("api", "en-vi"), ("đi học", "vi-en") })
                {
                    if (await Check(word, direction, 200)) await Check(word, direction, 200, true);
                }
            }
            if (await Check("api", "en-en", 200)) await Check("api", "en-en", 200, true);
            var repo = factory.Services.GetRequiredService<IVocabularyRepository>();
            var match = await repo.FindAsync("en:match", default);
            var selection = match?.Payload.Entries.SelectMany((entry, i) => entry.Phonetics.Select((p, j) =>
                new { entry = i, phonetic = j, reference = WikimediaAudioResolver.Identify(p) }))
                .Where(item => item.reference is not null).OrderByDescending(item => item.reference!.PageId == "825478").FirstOrDefault();
            if (selection is null)
            {
                audio.Add(new { word = "match", error = "missing_audio_reference" });
                passed = false;
            }
            else
            {
                var timer = Stopwatch.StartNew();
                using var response = await client.PostAsJsonAsync("/api/v1/vocabulary/audio/prepare",
                    new { word = "match", selection.entry, selection.phonetic });
                var ms = timer.ElapsedMilliseconds;
                var payload = await response.Content.ReadAsStringAsync();
                using var details = JsonDocument.Parse(payload);
                var error = details.RootElement.TryGetProperty("code", out var code) ? code.GetString() : null;
                var title = details.RootElement.TryGetProperty("title", out var message) ? message.GetString() : null;
                var length = 0;
                int? playback = null;
                string? hash = null;
                int? rangeStatus = null;
                if (response.IsSuccessStatusCode)
                {
                    using var file = await client.GetAsync($"/api/v1/vocabulary/audio?word=match&entry={selection.entry}&phonetic={selection.phonetic}");
                    playback = (int)file.StatusCode;
                    if (file.IsSuccessStatusCode)
                    {
                        var bytes = await file.Content.ReadAsByteArrayAsync();
                        length = bytes.Length;
                        hash = Convert.ToHexStringLower(System.Security.Cryptography.SHA256.HashData(bytes));
                        using var chunk = new HttpRequestMessage(HttpMethod.Get, file.RequestMessage!.RequestUri);
                        chunk.Headers.Range = new(0, 31);
                        using var partial = await client.SendAsync(chunk);
                        rangeStatus = (int)partial.StatusCode;
                        passed &= rangeStatus == 206 && (await partial.Content.ReadAsByteArrayAsync()).SequenceEqual(bytes.Take(32));
                    }
                }
                audio.Add(new { word = "match", source = selection.reference!.Identity, selection.entry, selection.phonetic,
                    status = (int)response.StatusCode, error, title, ms, playback, length, hash, rangeStatus });
                passed &= length > 32;
            }
            calls.AddRange(Current().Select(c => new { c.StartedAt, c.Model, c.HttpStatus, c.Outcome, c.ErrorCode, c.TotalTokens }));
            var count = await db.GetCollection<MongoDB.Bson.BsonDocument>(name).CountDocumentsAsync(MongoDB.Bson.BsonDocument.Parse("{}"));
            await File.WriteAllTextAsync(report, JsonSerializer.Serialize(new { started, enabled, settings.EnglishVietnameseCollectionName,
                settings.VietnameseEnglishCollectionName, rows, calls, audio, aiEntries = count, passed },
                new JsonSerializerOptions(JsonSerializerDefaults.Web) { WriteIndented = true }));
        }
        finally { await db.DropCollectionAsync(name); }
        Assert.True(passed, "One or more live dictionary cases failed. See LEWA_LIVE_REPORT.");
    }
}
