using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using System.Text.Json.Nodes;
using EnglishLearning.Api.Contracts;
using EnglishLearning.Api.Services;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;

namespace EnglishLearning.Api.Tests;

public sealed class WritingApiTests
{
    private const string Essay = "She go to school every day. I like it.\nYesterday we eat rice.";

    private sealed class Handler(Func<HttpRequestMessage, HttpResponseMessage> reply) : HttpMessageHandler
    {
        public List<string> Bodies { get; } = [];
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
        {
            Bodies.Add(request.Content is null ? "" : await request.Content.ReadAsStringAsync(cancellationToken));
            return reply(request);
        }
    }

    private static HttpResponseMessage Gemini(object corrections, string cefr = "B1")
    {
        var result = JsonNode.Parse(JsonSerializer.Serialize(corrections))!.AsObject();
        result["cefr"] = cefr;
        return new(HttpStatusCode.OK)
        {
            Content = JsonContent.Create(new
            {
                candidates = new[] { new { finishReason = "STOP", content = new { parts = new[] { new { text = result.ToJsonString() } } } } },
                usageMetadata = new { totalTokenCount = 42 }
            })
        };
    }

    private static readonly object GoodAndBad = new
    {
        sentences = new object[]
        {
            new { original = "She go to school every day.", corrected = "She goes to school every day.",
                edits = new object[]
                {
                    new { original = "go", suggestion = "goes", category = "VERB:SVA", message = "Chủ ngữ số ít cần động từ thêm -s." },
                    new { original = "went", suggestion = "goes", category = "VERB:SVA", message = "Không có trong câu gốc." },
                    new { original = "go", suggestion = "goes", category = "STYLE", message = "Nhóm lạ." },
                } },
            new { original = "This sentence is not in the essay.", corrected = "Invented.", edits = Array.Empty<object>() },
            new { original = "Yesterday we eat rice.", corrected = "Yesterday we ate rice.",
                edits = new object[] { new { original = "we eat rice", suggestion = "we ate rice", category = "VERB:TENSE", message = "Có 'yesterday' nên dùng quá khứ." } } },
        },
        upgrades = new object[]
        {
            new { original = "I like it.", suggestion = "I really enjoy it.", kind = "vocabulary", level = "B2", term = "enjoy", message = "'Enjoy' cụ thể hơn 'like'." },
            new { original = "Not in the essay.", suggestion = "Better.", kind = "grammar", level = "B2", term = "", message = "Bịa." },
            new { original = "I like it.", suggestion = "I like it.", kind = "cohesion", level = "B2", term = "", message = "Không đổi gì." },
            new { original = "every day", suggestion = "on a daily basis", kind = "vocabulary", level = "C1", term = "absent term", message = "Term không có trong gợi ý." },
            new { original = "go to school", suggestion = "attend school", kind = "style", level = "B2", term = "", message = "Loại lạ." },
        }
    };

    private static IConfiguration Config(string? provider = null, string? key = "test-key") =>
        new ConfigurationBuilder().AddInMemoryCollection(new Dictionary<string, string?>
        {
            ["WritingAi:Provider"] = provider, ["WritingAi:Api:ApiKey"] = key, ["WritingAi:Api:Model"] = "gemini-test",
        }).Build();

    private static WritingApiClient Api(Handler handler, IConfiguration configuration, int callsPerDay = 200)
    {
        var options = Options.Create(new WritingApiOptions { Model = "gemini-test", CallsPerDay = callsPerDay });
        return new(new HttpClient(handler), options, new WritingApiBudget(TimeProvider.System, options),
            TimeProvider.System, configuration, NullLogger<WritingApiClient>.Instance);
    }

    [Fact]
    public async Task Keeps_only_sentences_and_edits_that_quote_the_essay()
    {
        var result = await Api(new Handler(_ => Gemini(GoodAndBad)), Config()).CorrectAsync(Essay, null, default);

        Assert.Equal(2, result.Errors.Length);
        var first = result.Errors[0];
        Assert.Equal(0, first.SourceStart);
        Assert.Equal("She go to school every day.".Length, first.SourceEnd);
        var explanation = Assert.Single(first.Explanations!);
        Assert.Equal(("VERB:SVA", "go", "goes", WritingApiClient.TemplateVersion),
            (explanation.Category, explanation.Original, explanation.Suggestion, explanation.TemplateVersion));
        Assert.Equal(Essay.IndexOf("Yesterday", StringComparison.Ordinal), result.Errors[1].SourceStart);
        // Words shared on both sides are trimmed so the page can match the edit to its word-level change.
        var narrowed = Assert.Single(result.Errors[1].Explanations!);
        Assert.Equal(("eat", "ate"), (narrowed.Original, narrowed.Suggestion));
        Assert.Equal("She goes to school every day. I like it.\nYesterday we ate rice.", result.CorrectedText);
        Assert.Equal("gemini-test", result.Model);

        // Upgrades: kept only when they quote the essay, change it and use a known kind; a term must sit in the suggestion.
        Assert.Equal(2, result.Upgrades!.Length);
        var enjoy = result.Upgrades[0];
        Assert.Equal(("I like it.", "I really enjoy it.", "vocabulary", "B2", "enjoy"), (enjoy.Original, enjoy.Suggestion, enjoy.Kind, enjoy.Level, enjoy.Term));
        Assert.Equal("I like it.", Essay[enjoy.SourceStart..enjoy.SourceEnd]);
        Assert.Null(result.Upgrades[1].Term);
        Assert.Equal("on a daily basis", result.Upgrades[1].Suggestion);
    }

    [Fact]
    public async Task Tells_gemini_the_optional_level_hint_for_upgrades()
    {
        var handler = new Handler(_ => Gemini(new { sentences = Array.Empty<object>(), upgrades = Array.Empty<object>() }));
        await Api(handler, Config()).CorrectAsync(Essay, "B1", default);
        Assert.Contains("estimated at B1", handler.Bodies.Single());
    }

    [Fact]
    public async Task Sends_only_the_essay_with_the_key_in_a_header()
    {
        string? key = null;
        var handler = new Handler(request => { key = request.Headers.GetValues("x-goog-api-key").Single(); return Gemini(new { sentences = Array.Empty<object>() }); });
        var result = await Api(handler, Config()).CorrectAsync(Essay, null, default);
        Assert.Empty(result.Errors);
        Assert.Equal(Essay, result.CorrectedText);
        Assert.Equal("test-key", key);
        Assert.DoesNotContain("test-key", handler.Bodies.Single());
    }

    [Fact]
    public async Task Missing_key_quota_and_provider_errors_are_reported_without_saving()
    {
        var calls = 0;
        var noKey = Api(new Handler(_ => { calls++; return Gemini(GoodAndBad); }), Config(key: null));
        Assert.Equal(503, (await Assert.ThrowsAsync<WritingAiException>(() => noKey.CorrectAsync(Essay, null, default))).StatusCode);
        Assert.Equal(0, calls);

        var limited = Api(new Handler(_ => Gemini(GoodAndBad)), Config(), callsPerDay: 1);
        await limited.CorrectAsync(Essay, null, default);
        await Assert.ThrowsAsync<WritingAiException>(() => limited.CorrectAsync(Essay, null, default));

        var throttled = Api(new Handler(_ => { calls++; return new HttpResponseMessage(HttpStatusCode.TooManyRequests); }), Config());
        await Assert.ThrowsAsync<WritingAiException>(() => throttled.CorrectAsync(Essay, null, default));
        await Assert.ThrowsAsync<WritingAiException>(() => throttled.CorrectAsync(Essay, null, default));
        Assert.Equal(1, calls); // paused after the first 429

        var broken = Api(new Handler(_ => new HttpResponseMessage(HttpStatusCode.OK) { Content = new StringContent("{\"candidates\":[]}") }), Config());
        Assert.Equal(502, (await Assert.ThrowsAsync<WritingAiException>(() => broken.CorrectAsync(Essay, null, default))).StatusCode);
    }

    [Fact]
    public async Task Writing_grading_uses_gemini_for_both_cefr_and_corrections()
    {
        var api = new Handler(_ => Gemini(GoodAndBad, "B2"));
        var router = new WritingAnalysisRouter(Api(api, Config()));
        var result = await router.AnalyzeAsync(new SubmitWritingRequest { OriginalText = Essay, Corrections = true }, default);
        Assert.Single(api.Bodies);
        Assert.Equal("B2", result.Cefr);
        Assert.Equal(2, result.Errors.Length);
        Assert.Equal("gemini", result.Provenance!.Provider);
        Assert.Equal("gemini:gemini-test", result.Provenance.CefrRun);
        Assert.Equal("gemini:gemini-test", result.Provenance.GecRun);
        Assert.Contains(WritingAnalysisRouter.ApiWarning, result.Warnings);
    }

    [Fact]
    public async Task Api_mode_can_return_cefr_without_corrections()
    {
        var api = new Handler(_ => Gemini(new { sentences = Array.Empty<object>(), upgrades = Array.Empty<object>() }, "B2"));
        var router = new WritingAnalysisRouter(Api(api, Config("api")));
        var result = await router.AnalyzeAsync(new SubmitWritingRequest { OriginalText = Essay, Corrections = false }, default);
        Assert.Single(api.Bodies);
        Assert.Equal("B2", result.Cefr);
        Assert.Empty(result.Errors);
        Assert.Null(result.CorrectedText);
        Assert.Null(result.GecCoverage);
        Assert.Equal("gemini", result.Provenance!.Provider);
        Assert.Null(result.Provenance.GecRun);
        Assert.Equal("gemini:gemini-test", result.Provenance.CefrRun);
        Assert.Contains(WritingAnalysisRouter.ApiWarning, result.Warnings);
        Assert.Empty(result.Upgrades!);
    }

    [Fact]
    public async Task Api_failure_does_not_fall_back_to_the_local_model()
    {
        var calls = 0;
        var down = new Handler(_ => { calls++; return new HttpResponseMessage(HttpStatusCode.Forbidden); });
        var apiOnly = new WritingAnalysisRouter(Api(down, Config()));
        await Assert.ThrowsAsync<WritingAiException>(() => apiOnly.AnalyzeAsync(
            new SubmitWritingRequest { OriginalText = Essay, Corrections = true }, default));
        Assert.Equal(1, calls);
    }

    [Fact]
    public async Task Preflight_checks_short_input_without_calling_gemini()
    {
        var apiCalls = 0;
        var router = new WritingAnalysisRouter(Api(new Handler(_ => { apiCalls++; return Gemini(GoodAndBad); }), Config()));
        var result = await router.PreflightAsync(new WritingPreflightRequest { OriginalText = "Hi.", Corrections = true }, default);
        Assert.Equal("insufficient", result.InputAssessment!.Status);
        Assert.Contains("tooShort", result.InputAssessment.Reasons);
        Assert.Equal(0, apiCalls);
    }
}
