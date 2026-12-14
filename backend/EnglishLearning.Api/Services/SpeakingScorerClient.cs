using System.Globalization;
using System.Net.Http.Headers;
using System.Text.Json;
using EnglishLearning.Api.Contracts;

namespace EnglishLearning.Api.Services;

public sealed class SpeakingException(int status, string message, SpeakingRecordingIssue? recordingIssue = null) : Exception(message)
{
    public int Status { get; } = status;
    public SpeakingRecordingIssue? RecordingIssue { get; } = recordingIssue;
}
public interface ISpeakingScorer
{
    Task<SpeakingAssessment> ScoreAsync(byte[] wav, string referenceText, CancellationToken ct, SpeakingAttemptScope? scope = null);
}
public sealed class SpeakingScorerClient(HttpClient client) : ISpeakingScorer
{
    public async Task<SpeakingAssessment> ScoreAsync(byte[] wav, string referenceText, CancellationToken ct, SpeakingAttemptScope? scope = null)
    {
        using var form = new MultipartFormDataContent();
        using var audio = new ByteArrayContent(wav);
        audio.Headers.ContentType = new MediaTypeHeaderValue("audio/wav");
        form.Add(audio, "file", "recording.wav"); form.Add(new StringContent(referenceText), "text");
        if (scope is not null)
        {
            form.Add(new StringContent(scope.SentenceText), "sentenceText");
            form.Add(new StringContent(scope.StartWordIndex.ToString(CultureInfo.InvariantCulture)), "startWordIndex");
        }
        try
        {
            using var response = await client.PostAsync("score", form, ct);
            if (!response.IsSuccessStatusCode)
            {
                var status = (int)response.StatusCode;
                string? title = null;
                SpeakingRecordingIssue? issue = null;
                try
                {
                    using var problem = JsonDocument.Parse(await response.Content.ReadAsStringAsync(ct));
                    title = problem.RootElement.ValueKind == JsonValueKind.Object && problem.RootElement.TryGetProperty("title", out var value)
                        && value.ValueKind == JsonValueKind.String ? value.GetString() : null;
                    if (problem.RootElement.ValueKind == JsonValueKind.Object && problem.RootElement.TryGetProperty("recordingIssue", out var diagnostic))
                    {
                        var candidate = diagnostic.Deserialize<SpeakingRecordingIssue>(new JsonSerializerOptions(JsonSerializerDefaults.Web));
                        if (candidate is not null && IsValidRecordingIssue(candidate)) issue = candidate;
                    }
                }
                catch (JsonException) { }
                if (status is 400 or 413 or 422 or 429)
                    throw new SpeakingException(status == 422 ? 400 : status, title is { Length: > 0 and <= 400 } ? title : "Bản ghi chưa phù hợp. Vui lòng ghi lại.", issue);
                throw new SpeakingException(503, "Bộ chấm Speaking chưa sẵn sàng. Vui lòng thử lại sau.");
            }
            var result = await response.Content.ReadFromJsonAsync<SpeakingAssessment>(cancellationToken: ct);
            if (result is null || !IsValid(result, referenceText))
                throw new SpeakingException(502, "Bộ chấm trả về kết quả không hợp lệ. Vui lòng thử lại.");
            return result;
        }
        catch (OperationCanceledException) when (!ct.IsCancellationRequested)
        { throw new SpeakingException(504, "Bộ chấm phản hồi quá lâu. Vui lòng thử lại."); }
        catch (HttpRequestException)
        { throw new SpeakingException(503, "Không kết nối được bộ chấm Speaking. Vui lòng thử lại sau."); }
        catch (JsonException)
        { throw new SpeakingException(502, "Không đọc được kết quả từ bộ chấm Speaking."); }
    }

    public static bool IsValidRecordingIssue(SpeakingRecordingIssue issue) =>
        issue.Code is "too_quiet" or "phoneme_mismatch" or "no_speech_tokens" or "alignment_failed" or "clipping"
        && (issue.DurationSeconds is not { } seconds || double.IsFinite(seconds) && seconds is >= 0 and <= 12.03)
        && (issue.PhonemeEditRatio is not { } ratio || double.IsFinite(ratio) && ratio is >= 0 and <= 1)
        && (issue.Code != "clipping" || issue.HasClipping is true);

    public static bool IsValid(SpeakingAssessment result, string text)
    {
        var words = SpeakingReferenceText.Words.Matches(text.Replace('’', '\'')).Select(m => m.Value).ToArray();
        if (result.Status is not ("scored" or "partial") || string.IsNullOrWhiteSpace(result.ModelVersion) || result.ModelVersion.Length > 200
            || !double.IsFinite(result.DurationSeconds) || result.DurationSeconds is < .3 or > 12.03
            || !double.IsFinite(result.OverallScore) || result.OverallScore is < 0 or > 100
            || !double.IsFinite(result.Coverage) || result.Coverage is <= 0 or > 1
            || result.ReferenceTokenCount is < 1 or > 140 || result.Words is null || result.Words.Length != words.Length
            || result.Warnings is null || result.Warnings.Length > 10 || result.Warnings.Any(w => w is null || w.Length > 500)
            || string.IsNullOrWhiteSpace(result.Feedback) || result.Feedback.Length > 2000) return false;
        var scores = new List<double>();
        if (result.RecordingIssue is { } issue && (!IsValidRecordingIssue(issue)
            || issue.Code is not ("clipping" or "phoneme_mismatch") || result.Interpretation?.FeedbackMode != "record_again"
            || issue.DurationSeconds is { } seconds && Math.Abs(seconds - result.DurationSeconds) > .01)) return false;
        if (result.Interpretation is { } info && (string.IsNullOrWhiteSpace(info.CalibrationVersion) || info.CalibrationVersion.Length > 100
            || info.CalibrationMethod is not ("identity" or "affine" or "isotonic")
            || !double.IsFinite(info.PracticeThreshold) || info.PracticeThreshold is < .25 or > 1.95
            || !double.IsFinite(info.ReviewThreshold) || info.ReviewThreshold < info.PracticeThreshold || info.ReviewThreshold > 2
            || !double.IsFinite(info.MinimumCoverage) || info.MinimumCoverage is <= 0 or > 1
            || info.FeedbackMode is not ("normal" or "limited_coverage" or "record_again")
            || info.EvidenceScope != "speechocean762-supported-subset"
            || info.FeedbackMode == "normal" && result.Coverage < info.MinimumCoverage
            || info.FeedbackMode == "limited_coverage" && result.Coverage >= info.MinimumCoverage)) return false;
        for (var i = 0; i < words.Length; i++)
        {
            var word = result.Words[i];
            if (word is null || word.Index != i || !string.Equals(word.Text, words[i], StringComparison.OrdinalIgnoreCase)
                || word.Status is not ("scored" or "unsupported") || word.Phones is null || word.Phones.Length > 50) return false;
            if (word.FeedbackEligible is true && (result.Interpretation?.FeedbackMode != "record_again" ||
                word.Status != "scored" || !string.IsNullOrWhiteSpace(word.Reason))) return false;
            foreach (var p in word.Phones)
            {
                if (p is null || string.IsNullOrWhiteSpace(p.Symbol) || p.Symbol.Length > 12 || string.IsNullOrWhiteSpace(p.SourcePhone) || p.SourcePhone.Length > 8
                    || !double.IsFinite(p.Score) || p.Score is < 0 or > 2 || !double.IsFinite(p.StartSeconds) || !double.IsFinite(p.EndSeconds)
                    || p.StartSeconds < 0 || p.EndSeconds < p.StartSeconds || p.EndSeconds > result.DurationSeconds + .01
                    || p.RawScore is { } raw && (!double.IsFinite(raw) || raw is < 0 or > 2)) return false;
                if ((p.ConsonantReview is true || p.DetectorReview is true) && (result.Interpretation is not { } guidance
                    || guidance.FeedbackMode == "record_again" || !string.IsNullOrWhiteSpace(word.Reason)
                    || p.Score < guidance.ReviewThreshold)) return false;
                if (p.DetectorReview is true && (result.SentenceUncertainty is null || p.ConsonantReview is true))
                    return false;
                if (p.EvidenceLimited is true && (result.Interpretation is not { } limits
                    || limits.FeedbackMode == "record_again" || !string.IsNullOrWhiteSpace(word.Reason)
                    || p.RawScore is not { } original || original <= p.Score
                    || p.Score < limits.PracticeThreshold || p.Score >= limits.ReviewThreshold)) return false;
                scores.Add(p.Score);
            }
            if (word.Status == "unsupported" && (word.Phones.Length != 0 || word.Score is not null)) return false;
            if (word.Status == "scored" && (word.Phones.Length == 0 || word.Score is null || !double.IsFinite(word.Score.Value)
                || Math.Abs(word.Score.Value - word.Phones.Average(p => p.Score)) > .001)) return false;
        }
        return scores.Count > 0 && scores.Count <= result.ReferenceTokenCount
            && Math.Abs(result.Coverage - (double)scores.Count / result.ReferenceTokenCount) < .00001
            && ValidOverall(result, scores)
            && (result.Status == "scored") == (scores.Count == result.ReferenceTokenCount);
    }

    // Recompute the sentence estimate with the exact fitted artifact used by Python.
    // Legacy results and ungraded retries retain the original arithmetic check.
    private static readonly (string Version, double[] Weights) Quality = ReadQuality();

    private static (string, double[]) ReadQuality()
    {
        using var stream = typeof(SpeakingScorerClient).Assembly.GetManifestResourceStream("Speaking.Quality.v1.json")
            ?? throw new InvalidOperationException("Missing Speaking calibration.");
        using var json = JsonDocument.Parse(stream);
        var model = json.RootElement;
        var weights = model.GetProperty("sentence").EnumerateArray().Select(v => v.GetDouble()).ToArray();
        if (weights.Length != 3 || weights.Any(v => !double.IsFinite(v) || v < 0))
            throw new InvalidOperationException("Invalid Speaking calibration.");
        return (model.GetProperty("base_version").GetString() + "-" + model.GetProperty("id").GetString(), weights);
    }

    private static bool ValidOverall(SpeakingAssessment result, List<double> scores)
    {
        var mean = scores.Average() * 50;
        if (!result.ModelVersion.Contains("-qa1-", StringComparison.Ordinal))
            return result.SentenceUncertainty is null && Math.Abs(result.OverallScore - mean) < .02;
        if (result.ModelVersion != Quality.Version || result.Interpretation is null) return false;
        if (result.Interpretation.FeedbackMode == "record_again")
            return result.SentenceUncertainty is null && Math.Abs(result.OverallScore - mean) < .02;
        if (result.SentenceUncertainty is not { } entropy || !double.IsFinite(entropy) || entropy is < 0 or > 1)
            return false;
        var w = Quality.Weights;
        var estimate = 100 - w[0] * Math.Sqrt(Math.Max(0, 1 - mean / 100))
                           - w[1] * (1 - scores.Min() / 2) - w[2] * entropy;
        return Math.Abs(result.OverallScore - Math.Clamp(estimate, 0, mean)) < .01;
    }
}
