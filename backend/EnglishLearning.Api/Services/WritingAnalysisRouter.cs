using EnglishLearning.Api.Contracts;

namespace EnglishLearning.Api.Services;

/// <summary>Routes Writing grading to the configured Gemini API. There is no local-model fallback.</summary>
public sealed class WritingAnalysisRouter(WritingApiClient api)
{
    public const string ApiWarning = "Bài viết được đánh giá bằng Gemini API.";

    public string Mode => "api";

    // Kept for admin status and older integrations; the Writing feature always uses the API.
    public static string ReadMode(IConfiguration _) => "api";

    public Task<WritingAnalysis> AnalyzeAsync(SubmitWritingRequest request, CancellationToken ct) =>
        api.AnalyzeAsync(request, request.Topic, ct);

    public Task<WritingAnalysis> AnalyzeAsync(SubmitWritingRequest request, string? context, CancellationToken ct) =>
        api.AnalyzeAsync(request, context, ct);

    public Task<WritingFeedback> FeedbackAsync(string text, string? topic, WritingSuggestion[] errors, CancellationToken ct) =>
        api.FeedbackAsync(text, topic, errors, ct);

    public Task<WritingRelevance?> RelevanceAsync(string text, string prompt, CancellationToken ct) =>
        api.RelevanceAsync(text, prompt, ct);

    public Task<WritingCapabilities> CapabilitiesAsync(CancellationToken _) => Task.FromResult(api.Capabilities());

    public Task<WritingPreflight> PreflightAsync(WritingPreflightRequest request, CancellationToken _) =>
        Task.FromResult(api.Preflight(request));
}
