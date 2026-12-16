using EnglishLearning.Api.Contracts;

namespace EnglishLearning.Api.Services;

/// <summary>Submissions always use the local models. External advice is separate and read-only.</summary>
public sealed class WritingAnalysisRouter(WritingAiClient local, WritingApiClient api, IConfiguration configuration)
{
    public static bool AllowsApi(IConfiguration settings) =>
        settings.GetValue<bool?>("WritingAi:Api:AllowLearnerChoice") ??
        (ReadMode(settings) != "local" || !string.IsNullOrWhiteSpace(settings["WritingAi:Api:ApiKey"]));

    public bool ApiEnabled => AllowsApi(configuration) && api.Available;

    public static string ReadMode(IConfiguration settings) => settings["WritingAi:Provider"]?.Trim().ToLowerInvariant() switch
    {
        "api" => "api",
        "auto" => "auto",
        _ => "local",
    };

    public async Task<WritingAnalysis> AnalyzeAsync(SubmitWritingRequest request, CancellationToken ct)
    {
        if (request.Mode is not ("assessment" or "practice") || (!request.Corrections && request.Mode == "practice"))
            throw new WritingAiException("Vui lòng kiểm tra chế độ nộp bài.", 400);
        return (await local.AnalyzeAsync(request, ct)) with { Mode = request.Mode };
    }

    public async Task<WritingCapabilities> CapabilitiesAsync(CancellationToken ct) =>
        (await local.CapabilitiesAsync(ct)) with { ApiEnabled = ApiEnabled };

    public Task<WritingReferenceResponse> ReferenceAsync(string text, string? cefr, CancellationToken ct)
    {
        if (!ApiEnabled) throw new WritingAiException("Gợi ý tham khảo chưa được bật.");
        return api.ReferenceAsync(text, cefr, ct);
    }
}
