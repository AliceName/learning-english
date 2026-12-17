using System.Diagnostics;
using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using EnglishLearning.Api.Contracts;
using EnglishLearning.Api.Services;
using Microsoft.AspNetCore.Hosting;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;

namespace EnglishLearning.Api.Tests;

public sealed class WritingPreviewFactAttribute : FactAttribute
{
    public WritingPreviewFactAttribute()
    {
        if (string.IsNullOrWhiteSpace(Environment.GetEnvironmentVariable("WRITING_PREVIEW_SMOKE_URL"))
            || string.IsNullOrWhiteSpace(Environment.GetEnvironmentVariable(SqlServerTestTarget.ConnectionVariable)))
            Skip = "Requires the loopback candidate worker and the approved disposable SQL test catalog.";
    }
}

public sealed partial class RegistrationSqlServerTests
{
    [WritingPreviewFact]
    public async Task Checkpoint_preview_submits_and_reloads_owned_rubric_feedback()
    {
        var worker = new Uri(Environment.GetEnvironmentVariable("WRITING_PREVIEW_SMOKE_URL")!);
        Assert.True(worker.IsLoopback && worker.Scheme == "http" && worker.Port != 8000);
        using var catalogue = new TaskCatalogueFixture();
        var task = catalogue.Task with
        {
            Prompt = "Describe a volunteer activity and explain your plans for the next visit.",
            Requirements = ["Describe what you did as a volunteer.", "Explain what you plan to do next time.",
                "State how much money you were paid."]
        };
        task = task with { Version = WritingTaskLibrary.Version(task) };
        catalogue.Write(task);
        var owner = await SignIn(await RegisterLoginUser());
        var other = await SignIn(await RegisterLoginUser());
        await using var preview = factory.WithWebHostBuilder(builder => builder
            .ConfigureAppConfiguration((_, config) => config.AddInMemoryCollection(new Dictionary<string, string?>
            {
                ["WritingAi:Provider"] = "local",
                ["WritingAi:RubricFeedback"] = "true",
                ["WritingTasks:CataloguePath"] = catalogue.Path
            }))
            .ConfigureServices(services =>
                services.AddHttpClient<WritingAiClient>(client => client.BaseAddress = worker)));
        using var client = preview.CreateClient();
        client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", owner.AccessToken);
        const string essay = "On Saturday, I volunteered at our neighborhood library. I helps the librarian sort the new books and recorded their titles on a sheet. Several children came to ask for stories about animals, so I showed them a shelf of picture books. One parent asked me how to get a library card, and I pointed out the desk near the entrance. I enjoyed meeting readers of different ages. Next weekend, I plan to return and help prepare a small reading session for children who are learning English.";
        const string route = "/api/v1/writing/submissions";
        var preflight = await client.PostAsJsonAsync("/api/v1/writing/preflight", new { originalText = essay, corrections = true });
        Assert.Equal(HttpStatusCode.OK, preflight.StatusCode);
        Assert.Equal(80, (await preflight.Content.ReadFromJsonAsync<WritingPreflight>())!.GecInputLimit);
        var capabilities = await client.GetFromJsonAsync<WritingCapabilities>("/api/v1/writing/capabilities");
        Assert.Equal(30, capabilities?.FeedbackMinWords);
        Assert.Equal(300, capabilities?.FeedbackMaxWords);

        var request = new SubmitWritingRequest { OriginalText = essay, Corrections = true, TaskId = task.Id,
            TaskVersion = task.Version, RequestId = Guid.NewGuid() };
        var clock = Stopwatch.StartNew();
        var response = await client.PostAsJsonAsync(route, request);
        var submitSeconds = clock.Elapsed.TotalSeconds;
        Assert.Equal(HttpStatusCode.Created, response.StatusCode);
        var submitted = (await response.Content.ReadFromJsonAsync<WritingSubmissionResponse>())!;
        Assert.Equal("gotutiyan/gector-deberta-large-5k", submitted.Provenance?.GecRun);
        Assert.Equal(64, submitted.Provenance!.GecModelSha256!.Length);
        Assert.Equal("cefr-my-first-run", submitted.Provenance.CefrRun);
        Assert.NotEmpty(submitted.Errors);
        Assert.Equal(submitted.Errors.Length, submitted.GecCoverage?.Changed);
        Assert.Equal(essay, submitted.OriginalText);
        Assert.Null(submitted.Feedback);

        var savedRoute = $"{route}/{submitted.SubmissionId}";
        using var replay = await client.PostAsJsonAsync(route, request);
        Assert.Equal(HttpStatusCode.OK, replay.StatusCode);
        Assert.Equal(submitted.SubmissionId, (await replay.Content.ReadFromJsonAsync<WritingSubmissionResponse>())!.SubmissionId);

        // Prove the saved snapshot remains authoritative even if the catalog has changed.
        catalogue.Write(task with { Prompt = "Different exercise." });
        clock.Restart();
        using var feedback = await client.PostAsync($"{savedRoute}/feedback", null);
        var feedbackSeconds = clock.Elapsed.TotalSeconds;
        Assert.Equal(HttpStatusCode.OK, feedback.StatusCode);
        var rated = (await feedback.Content.ReadFromJsonAsync<WritingSubmissionResponse>())!;
        Assert.Equal("ready", rated.Feedback?.Status);
        Assert.Equal("vi-rubric-sentence-id-v2", rated.Feedback!.PromptVersion);
        var coverage = Assert.IsType<WritingTaskCoverage[]>(rated.Feedback.TaskCoverage);
        Assert.Equal(task.Requirements, coverage.Select(point => point.Requirement));
        Assert.Equal("missing", coverage[^1].Status);
        Assert.Null(coverage[^1].Evidence);
        Assert.Equal(essay, rated.OriginalText);
        Assert.Equal(submitted.CorrectedText, rated.CorrectedText);
        using var repeat = await client.PostAsync($"{savedRoute}/feedback", null);
        Assert.Equal(HttpStatusCode.OK, repeat.StatusCode);
        var reloaded = (await client.GetFromJsonAsync<WritingSubmissionResponse>(savedRoute))!;
        Assert.Equal(rated.Feedback.TaskCoverage, reloaded.Feedback!.TaskCoverage);

        var revisionResponse = await client.PostAsJsonAsync(route, new SubmitWritingRequest
            { ParentSubmissionId = submitted.SubmissionId, OriginalText = essay.Replace("I helps", "I helped"), Corrections = true });
        Assert.Equal(HttpStatusCode.Created, revisionResponse.StatusCode);
        var revision = (await revisionResponse.Content.ReadFromJsonAsync<WritingSubmissionResponse>())!;
        Assert.Equal(2, revision.VersionNumber);
        Assert.Equal(task.Requirements, revision.Task!.Requirements);
        Assert.Null(revision.Feedback);
        client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", other.AccessToken);
        Assert.Equal(HttpStatusCode.NotFound, (await client.GetAsync(savedRoute)).StatusCode);
        Assert.Equal(HttpStatusCode.NotFound, (await client.PostAsync($"{savedRoute}/feedback", null)).StatusCode);
        Console.WriteLine($"Writing preview submit={submitSeconds:F2}s feedback={feedbackSeconds:F2}s");
    }
}
