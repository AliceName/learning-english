using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text.Json;
using EnglishLearning.Api.Authentication;
using EnglishLearning.Api.Contracts;
using EnglishLearning.Api.Data;
using EnglishLearning.Api.Entities;
using EnglishLearning.Api.Services;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;

namespace EnglishLearning.Api.Tests;

public sealed class WritingVersionTests
{
    private const string Submissions = "/api/v1/writing/submissions";

    [Fact]
    public async Task Versions_branch_from_old_sources_keep_targets_and_replay_safely()
    {
        var database = Guid.NewGuid().ToString();
        var ai = new WritingHandler();
        await using var factory = new WebApplicationFactory<Program>().WithWebHostBuilder(builder =>
            builder.UseEnvironment("Development")
                .ConfigureAppConfiguration((_, configuration) => configuration.AddInMemoryCollection(new Dictionary<string, string?>
                {
                    ["Jwt:SigningKey"] = TestJwt.SigningKey, ["ConnectionStrings:DefaultConnection"] = "test-only"
                }))
                .ConfigureServices(services =>
                {
                    services.RemoveAll<EnglishLearningDbContext>();
                    services.AddScoped(_ => new EnglishLearningDbContext(new DbContextOptionsBuilder<EnglishLearningDbContext>()
                        .UseInMemoryDatabase(database).Options));
                    services.AddHttpClient<WritingAiClient>().ConfigurePrimaryHttpMessageHandler(() => ai);
                }));
        await VerifyVersions(factory, ai, "owner@example.test", "other@example.test");
    }

    private sealed class ControlledGemini : HttpMessageHandler
    {
        internal readonly TaskCompletionSource Started = new(TaskCreationOptions.RunContinuationsAsynchronously);
        internal readonly TaskCompletionSource Release = new(TaskCreationOptions.RunContinuationsAsynchronously);
        internal int Calls;

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            Interlocked.Increment(ref Calls);
            Started.TrySetResult();
            await Release.Task.WaitAsync(TimeSpan.FromSeconds(10), token);
            var data = JsonSerializer.Serialize(new { sentences = Array.Empty<object>(), upgrades = Array.Empty<object>() });
            return new(HttpStatusCode.OK) { Content = JsonContent.Create(new
            {
                candidates = new[] { new { finishReason = "STOP", content = new { parts = new[] { new { text = data } } } } }
            }) };
        }
    }

    [Fact]
    public async Task Reference_requires_owned_saved_submission_and_fresh_consent_and_never_rewrites_it()
    {
        var database = Guid.NewGuid().ToString();
        var external = new ControlledGemini();
        await using var factory = new WebApplicationFactory<Program>().WithWebHostBuilder(builder =>
            builder.UseEnvironment("Development")
                .ConfigureAppConfiguration((_, config) => config.AddInMemoryCollection(new Dictionary<string, string?>
                {
                    ["Jwt:SigningKey"] = TestJwt.SigningKey, ["ConnectionStrings:DefaultConnection"] = "test-only",
                    ["WritingAi:Api:ApiKey"] = "synthetic", ["WritingAi:Api:AllowLearnerChoice"] = "true",
                    ["WritingAi:Api:Model"] = "gemini-test", ["WritingAi:Api:CallsPerDay"] = "5", ["WritingAi:Provider"] = "local"
                }))
                .ConfigureServices(services =>
                {
                    services.RemoveAll<EnglishLearningDbContext>();
                    services.AddScoped(_ => new EnglishLearningDbContext(new DbContextOptionsBuilder<EnglishLearningDbContext>()
                        .UseInMemoryDatabase(database).Options));
                    services.AddHttpClient<WritingAiClient>().ConfigurePrimaryHttpMessageHandler(() => new WritingHandler());
                    services.RemoveAll<WritingApiClient>();
                    services.AddScoped(sp => ActivatorUtilities.CreateInstance<WritingApiClient>(sp, new HttpClient(external, false)));
                }));
        using var client = factory.CreateClient();
        using var outsider = factory.CreateClient();
        using (var scope = factory.Services.CreateScope())
        {
            var db = scope.ServiceProvider.GetRequiredService<EnglishLearningDbContext>();
            var user = new User { Email = "test@example.test", FullName = "Learner", PasswordHash = "test", IsActive = true };
            var other = new User { Email = "second@example.test", FullName = "Other", PasswordHash = "test", IsActive = true };
            db.Users.AddRange(user, other);
            await db.SaveChangesAsync();
            client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer",
                scope.ServiceProvider.GetRequiredService<JwtTokenService>().CreateToken(user).AccessToken);
            outsider.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer",
                scope.ServiceProvider.GetRequiredService<JwtTokenService>().CreateToken(other).AccessToken);
        }

        var request = new { originalText = "An example.", corrections = true, requestId = Guid.NewGuid() };
        var created = await Submit(client, request, HttpStatusCode.Created);
        var path = Submissions + "/" + created.SubmissionId;
        var before = await client.GetStringAsync(path);
        var advice = path + "/reference";
        var consent = new { externalConsent = true };
        Assert.Equal(HttpStatusCode.BadRequest, (await client.PostAsJsonAsync(Submissions,
            new { originalText = "Test.", corrections = true, mode = "api", externalConsent = true })).StatusCode);
        Assert.Equal(HttpStatusCode.BadRequest, (await client.PostAsJsonAsync(advice, new { externalConsent = false })).StatusCode);
        Assert.Equal(HttpStatusCode.BadRequest, (await client.PostAsJsonAsync(advice,
            new { externalConsent = true, originalText = "Different" })).StatusCode);
        Assert.Equal(HttpStatusCode.NotFound, (await outsider.PostAsJsonAsync(advice, consent)).StatusCode);
        Assert.Equal(0, external.Calls);
        var pending = client.PostAsJsonAsync(advice, consent);
        await external.Started.Task.WaitAsync(TimeSpan.FromSeconds(10));
        try
        {
            using var repeated = await client.PostAsJsonAsync(advice, consent);
            Assert.Equal(HttpStatusCode.Conflict, repeated.StatusCode);
        }
        finally { external.Release.TrySetResult(); }
        using var response = await pending;
        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
        var extra = (await response.Content.ReadFromJsonAsync<WritingReferenceResponse>())!;
        Assert.Equal("gemini", extra.Provider);
        Assert.Equal(before, await client.GetStringAsync(path));
        Assert.Equal("assessment", created.Mode);
        Assert.Equal(created.SubmissionId, (await Submit(client, request, HttpStatusCode.OK)).SubmissionId);
        Assert.Equal(1, external.Calls);
    }

    internal static async Task VerifyVersions(WebApplicationFactory<Program> factory, WritingHandler ai, string ownerEmail, string otherEmail)
    {
        using var ownerClient = factory.CreateClient();
        using var otherClient = factory.CreateClient();
        int legacyId;
        using (var scope = factory.Services.CreateScope())
        {
            var db = scope.ServiceProvider.GetRequiredService<EnglishLearningDbContext>();
            var owner = new User { Email = ownerEmail, FullName = "Owner", PasswordHash = "test", TargetLevel = "B2", IsActive = true };
            var other = new User { Email = otherEmail, FullName = "Other", PasswordHash = "test", IsActive = true };
            db.Users.AddRange(owner, other);
            await db.SaveChangesAsync();
            var legacyRow = new WritingSubmission { UserId = owner.UserId, Topic = "Shared topic", OriginalText = "Legacy text.",
                ErrorsJson = """[{"original":"Legacy text.","suggestion":"Earlier text."}]""", CorrectedText = "Earlier text.", CefrLevel = "A2" };
            db.WritingSubmissions.Add(legacyRow);
            await db.SaveChangesAsync();
            legacyId = legacyRow.SubmissionId;
            var tokens = scope.ServiceProvider.GetRequiredService<JwtTokenService>();
            ownerClient.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", tokens.CreateToken(owner).AccessToken);
            otherClient.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", tokens.CreateToken(other).AccessToken);
        }

        var key = Guid.NewGuid();
        var firstRequest = new { topic = "Shared topic", originalText = "My first version.", corrections = true, requestId = key };
        var first = await Submit(ownerClient, firstRequest);
        Assert.Equal(1, first.VersionNumber);
        Assert.Equal("B2", first.TargetCefr);
        Assert.Equal("A2", first.CefrLevel);
        Assert.Equal(first.SubmissionId, first.PracticeRootId);
        Assert.Null(first.ParentSubmissionId);
        Assert.Equal("My first version. Corrected.", first.CorrectedText);
        async Task SetProfileTarget(string? targetLevel)
        {
            using var updated = await ownerClient.PutAsJsonAsync("/api/v1/auth/me", new { fullName = "Owner", targetLevel });
            Assert.Equal(HttpStatusCode.OK, updated.StatusCode);
        }

        Assert.Equal(HttpStatusCode.BadRequest, (await ownerClient.PostAsJsonAsync(Submissions,
            new { originalText = "Cannot override the profile.", targetCefr = "A1" })).StatusCode);
        await SetProfileTarget("C1");
        var second = await Submit(ownerClient, new { parentSubmissionId = first.SubmissionId, originalText = "Second version." });
        var third = await Submit(ownerClient, new { parentSubmissionId = second.SubmissionId, originalText = "Third version." });
        var fourth = await Submit(ownerClient, new { parentSubmissionId = first.SubmissionId, originalText = "From version one." });
        Assert.Equal(new int?[] { 2, 3, 4 }, new[] { second.VersionNumber, third.VersionNumber, fourth.VersionNumber });
        Assert.Equal("C1", second.TargetCefr);
        Assert.Equal("C1", third.TargetCefr);
        Assert.Equal(first.SubmissionId, fourth.ParentSubmissionId);
        Assert.Equal(1, fourth.ParentVersionNumber);
        Assert.Equal(first.SubmissionId, fourth.PracticeRootId);
        Assert.Equal("C1", fourth.TargetCefr);
        Assert.Equal("B2", (await ownerClient.GetFromJsonAsync<WritingSubmissionResponse>(Submissions + "/" + first.SubmissionId))!.TargetCefr);
        var calls = ai.Calls;
        var replay = await Submit(ownerClient, firstRequest, HttpStatusCode.OK);
        Assert.Equal(first.SubmissionId, replay.SubmissionId);
        Assert.Equal(calls, ai.Calls);
        Assert.Equal(HttpStatusCode.Conflict, (await ownerClient.PostAsJsonAsync(Submissions, new { originalText = "Different text.", requestId = key })).StatusCode);
        Assert.Equal(HttpStatusCode.NotFound, (await otherClient.PostAsJsonAsync(Submissions,
            new { parentSubmissionId = first.SubmissionId, originalText = "Another learner's text." })).StatusCode);
        Assert.Equal(HttpStatusCode.NotFound, (await otherClient.GetAsync(Submissions + "/" + first.SubmissionId)).StatusCode);
        Assert.Equal(HttpStatusCode.NotFound, (await otherClient.GetAsync(Submissions + "?practiceRootId=" + first.SubmissionId)).StatusCode);
        var legacy = (await ownerClient.GetFromJsonAsync<WritingSubmissionResponse>(Submissions + "/" + legacyId))!;
        Assert.False(legacy.TargetRecorded);
        Assert.Null(legacy.TargetCefr);
        Assert.Single(legacy.Errors);
        Assert.Equal(1, legacy.VersionNumber);
        Assert.Equal(calls, ai.Calls);

        Assert.Equal("B2", replay.TargetCefr);
        await SetProfileTarget(null);
        var twinRequest = new { parentSubmissionId = first.SubmissionId, originalText = "Concurrent retries.", requestId = Guid.NewGuid() };
        var replies = await Task.WhenAll(ownerClient.PostAsJsonAsync(Submissions, twinRequest), ownerClient.PostAsJsonAsync(Submissions, twinRequest));
        Assert.Contains(replies, reply => reply.StatusCode == HttpStatusCode.Created);
        Assert.Contains(replies, reply => reply.StatusCode == HttpStatusCode.OK);
        var twins = await Task.WhenAll(replies.Select(reply => reply.Content.ReadFromJsonAsync<WritingSubmissionResponse>()));
        Assert.Equal(twins[0]!.SubmissionId, twins[1]!.SubmissionId);
        Assert.Equal(5, twins[0]!.VersionNumber);
        Assert.Null(twins[0]!.TargetCefr);
        Assert.True(twins[0]!.TargetRecorded);
        var next = await Task.WhenAll(Submit(ownerClient, new { parentSubmissionId = second.SubmissionId, originalText = "Parallel first." }),
            Submit(ownerClient, new { parentSubmissionId = third.SubmissionId, originalText = "Parallel second." }));
        Assert.Equal(new int?[] { 6, 7 }, next.Select(row => row.VersionNumber).Order());
        var history = (await ownerClient.GetFromJsonAsync<WritingHistory>(Submissions + $"?practiceRootId={first.SubmissionId}"))!;
        Assert.Equal(Enumerable.Range(1, 7).Reverse().Select(i => (int?)i), history.Items.Select(row => row.VersionNumber));
        Assert.Equal(new string?[] { null, null, null, "C1", "C1", "C1", "B2" }, history.Items.Select(row => row.TargetCefr));
        Assert.DoesNotContain(history.Items, row => row.SubmissionId == legacyId);
        var original = (await ownerClient.GetFromJsonAsync<WritingSubmissionResponse>(Submissions + "/" + first.SubmissionId))!;
        Assert.Equal(first.OriginalText, original.OriginalText);
        Assert.Equal(first.CorrectedText, original.CorrectedText);
        Assert.Equal(first.Provenance, original.Provenance);

        var practice = new { parentSubmissionId = first.SubmissionId, originalText = "She go home.",
            corrections = true, mode = "practice", requestId = Guid.NewGuid() };
        var guided = await Submit(ownerClient, practice);
        Assert.Equal("practice", guided.Mode);
        Assert.Null(guided.CorrectedText);
        Assert.Empty(guided.Errors);
        var saved = (await ownerClient.GetFromJsonAsync<WritingSubmissionResponse>(Submissions + "/" + guided.SubmissionId))!;
        Assert.Equal("goes", Assert.Single(Assert.Single(saved.Guidance!.Groups)).Suggestion);
        Assert.Equal(first.SubmissionId, saved.PracticeRootId);
        Assert.Equal(guided.SubmissionId, (await Submit(ownerClient, practice, HttpStatusCode.OK)).SubmissionId);
        Assert.Equal(HttpStatusCode.Conflict, (await ownerClient.PostAsJsonAsync(Submissions,
            new { practice.parentSubmissionId, practice.originalText, practice.corrections, practice.requestId, mode = "assessment" })).StatusCode);
        Assert.Equal(HttpStatusCode.NotFound, (await otherClient.GetAsync(Submissions + "/" + guided.SubmissionId)).StatusCode);
        Assert.Equal(HttpStatusCode.BadRequest, (await ownerClient.PostAsJsonAsync(Submissions,
            new { originalText = "No consent.", mode = "api", corrections = true })).StatusCode);
        var full = await Submit(ownerClient, new { parentSubmissionId = guided.SubmissionId, practice.originalText, mode = "assessment", corrections = true });
        Assert.Equal("assessment", full.Mode);
        Assert.Null(full.Guidance);
        Assert.Equal(guided.SubmissionId, full.ParentSubmissionId);
    }

    private static async Task<WritingSubmissionResponse> Submit(HttpClient client, object request, HttpStatusCode status = HttpStatusCode.Created)
    {
        using var result = await client.PostAsJsonAsync(Submissions, request);
        Assert.Equal(status, result.StatusCode);
        return (await result.Content.ReadFromJsonAsync<WritingSubmissionResponse>())!;
    }

    internal sealed class WritingHandler : HttpMessageHandler
    {
        private int calls;
        public int Calls => calls;

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
        {
            Interlocked.Increment(ref calls);
            using var body = JsonDocument.Parse(await request.Content!.ReadAsStringAsync(cancellationToken));
            if (body.RootElement.TryGetProperty("guided", out var guided) && guided.GetBoolean())
            {
                var tip = new WritingHint("suggest", 0, 12, "Kiểm tra động từ.", "go", "goes", 4, 6);
                return new(HttpStatusCode.OK) { Content = JsonContent.Create(
                    new WritingAnalysis("B1", null, [], [], Guidance: new([[tip]], 1, 1))) };
            }
            Assert.Equal(2, body.RootElement.EnumerateObject().Count());
            var text = body.RootElement.GetProperty("text").GetString()!;
            var corrected = body.RootElement.GetProperty("corrections").GetBoolean() ? text + " Corrected." : null;
            return new(HttpStatusCode.OK)
            {
                Content = JsonContent.Create(new WritingAnalysis("A2", corrected, corrected is null ? [] : [new(text, corrected)],
                    [], new("synthetic-cefr", new string('a', 64))))
            };
        }
    }
}
