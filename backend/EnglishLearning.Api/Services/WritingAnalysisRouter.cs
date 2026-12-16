using EnglishLearning.Api.Contracts;

namespace EnglishLearning.Api.Services;

/// <summary>Uses the explicitly configured provider; never silently switches providers.</summary>
public sealed class WritingAnalysisRouter
{
    public const string ApiWarning = "Bài viết được đánh giá bằng Gemini API.";
    private readonly WritingApiClient api;
    private readonly WritingAiClient? local;

    public WritingAnalysisRouter(WritingApiClient api) { this.api = api; }

    [Microsoft.Extensions.DependencyInjection.ActivatorUtilitiesConstructor]
    public WritingAnalysisRouter(WritingApiClient api, WritingAiClient local, IConfiguration settings) : this(api)
    {
        this.local = local;
        Mode = ReadMode(settings);
    }

    public string Mode { get; } = "api";

    public static string ReadMode(IConfiguration settings) => settings["WritingAi:Provider"]?.Trim().ToLowerInvariant() switch
    {
        null or "" or "api" or "gemini" => "api",
        "local" => "local",
        _ => throw new InvalidOperationException("WritingAi:Provider must be api or local.")
    };

    public Task<WritingAnalysis> AnalyzeAsync(SubmitWritingRequest request, CancellationToken ct) =>
        AnalyzeAsync(request, request.Topic, ct);

    public Task<WritingAnalysis> AnalyzeAsync(SubmitWritingRequest request, string? context, CancellationToken ct) =>
        Mode == "local" ? local!.AnalyzeAsync(request, ct) : api.AnalyzeAsync(request, context, ct);

    public Task<WritingFeedback> FeedbackAsync(string text, string? topic, WritingSuggestion[] errors, CancellationToken ct) =>
        Mode == "local" ? local!.FeedbackAsync(text, topic, errors, ct) : api.FeedbackAsync(text, topic, errors, ct);

    public Task<WritingRelevance?> RelevanceAsync(string text, string prompt, CancellationToken ct) =>
        Mode == "local" ? local!.RelevanceAsync(text, prompt, ct) : api.RelevanceAsync(text, prompt, ct);

    public Task<WritingCapabilities> CapabilitiesAsync(CancellationToken ct) =>
        Mode == "local" ? local!.CapabilitiesAsync(ct) : Task.FromResult(api.Capabilities());

    public Task<WritingPreflight> PreflightAsync(WritingPreflightRequest request, CancellationToken ct) =>
        Mode == "local" ? local!.PreflightAsync(request, ct) : Task.FromResult(api.Preflight(request));
}
