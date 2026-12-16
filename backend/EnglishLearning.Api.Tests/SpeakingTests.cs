using System.Net;
using System.Net.Http.Json;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using EnglishLearning.Api.Contracts;
using EnglishLearning.Api.Services;
using Microsoft.AspNetCore.Http;

namespace EnglishLearning.Api.Tests;

public sealed class SpeakingContractTests
{
    [Fact]
    public void Calibrated_sentence_score_must_match_the_same_model_and_evidence()
    {
        var info = new SpeakingInterpretation("cal1-test", "identity", 1.1, 1.5, true, .8, "normal", "speechocean762-supported-subset");
        var sample = Result() with
        {
            Interpretation = info, OverallScore = 55.24,
            Words = [Result().Words[0] with { Phones = [new("W", "w", 2, .1, .2), new("IY0", "iː", 1, .3, .4)] }],
            ModelVersion = "gop-ctc-mlp-68505cc756b1fbf8-ref2-470077d127db-cal1-f38fe9a705ac1e16-readctx1-16cc4f3168e7-word-evidence1-support1-aa7bb360f35d4dbf-connected1-consonants1-match2-b453c46e4916-qa1-641ce645e3803970"
        };
        var payload = JsonSerializer.SerializeToNode(sample, JsonSerializerOptions.Web)!;
        payload["sentenceUncertainty"] = 0.10;
        payload["words"]![0]!["phones"]![0]!["detectorReview"] = true;
        var calibrated = payload.Deserialize<SpeakingAssessment>(JsonSerializerOptions.Web)!;
        Assert.True(SpeakingScorerClient.IsValid(calibrated, "We"));
        Assert.False(SpeakingScorerClient.IsValid(calibrated with { OverallScore = 75 }, "We"));
        Assert.False(SpeakingScorerClient.IsValid(calibrated with { ModelVersion = "legacy", OverallScore = 75 }, "We"));
        Assert.False(SpeakingScorerClient.IsValid(calibrated with { Interpretation = info with { FeedbackMode = "record_again" } }, "We"));
        Assert.False(SpeakingScorerClient.IsValid(sample with { OverallScore = 75 }, "We"));
        payload["sentenceUncertainty"] = -0.10;
        Assert.False(SpeakingScorerClient.IsValid(payload.Deserialize<SpeakingAssessment>(JsonSerializerOptions.Web)!, "We"));
        var stored = JsonSerializer.SerializeToNode(calibrated, JsonSerializerOptions.Web)!;
        Assert.Equal(.1, stored["sentenceUncertainty"]!.GetValue<double>());
        Assert.True(stored["words"]![0]!["phones"]![0]!["detectorReview"]?.GetValue<bool>() == true);
        stored["words"]![0]!["phones"]![0]!["consonantReview"] = true;
        Assert.False(SpeakingScorerClient.IsValid(stored.Deserialize<SpeakingAssessment>(JsonSerializerOptions.Web)!, "We"));
    }

    private static SpeakingAssessment Result() => new("scored", "test-model", 1, 75, 1, 2,
        [new(0, "We", "scored", 1.5, [new("W", "w", 1, .1, .2), new("IY0", "iː", 2, .3, .4)], null)], [], "Nghe lại bản ghi.");

    [Fact]
    public void Consonant_review_round_trips_only_for_reliable_words_without_changing_scores()
    {
        var info = new SpeakingInterpretation("cal1-test", "identity", 1.1, 1.5, true, .8, "normal", "speechocean762-supported-subset");
        var word = Result().Words[0] with { Phones = [new("W", "w", 2, .1, .2), new("IY0", "iː", 1, .3, .4)] };
        var original = Result() with { Words = [word], Interpretation = info };
        var payload = JsonSerializer.SerializeToNode(original, JsonSerializerOptions.Web)!;
        var phones = payload["words"]![0]!["phones"]!;
        Assert.Null(phones[0]!["consonantReview"]);
        phones[0]!["consonantReview"] = true;
        var value = payload.Deserialize<SpeakingAssessment>(JsonSerializerOptions.Web)!;
        Assert.True(SpeakingScorerClient.IsValid(value, "We"));
        var saved = JsonSerializer.SerializeToNode(value, JsonSerializerOptions.Web)!;
        Assert.True(saved["words"]![0]!["phones"]![0]!["consonantReview"]?.GetValue<bool>() == true);
        Assert.False(SpeakingScorerClient.IsValid(value with { Interpretation = info with { FeedbackMode = "record_again" } }, "We"));
        Assert.False(SpeakingScorerClient.IsValid(value with { Words = [value.Words[0] with { Reason = "partial" }] }, "We"));
        phones[1]!["consonantReview"] = true;
        Assert.False(SpeakingScorerClient.IsValid(payload.Deserialize<SpeakingAssessment>(JsonSerializerOptions.Web)!, "We"));
    }

    [Fact]
    public void Evidence_limit_survives_storage_and_requires_a_lowered_score_on_a_reliable_word()
    {
        var info = new SpeakingInterpretation("cal1-test", "identity", 1.1, 1.5, true, .8, "normal", "speechocean762-supported-subset");
        var word = Result().Words[0] with { Score = 1.7, Phones = [new("W", "w", 1.4, .1, .2, 1.99), new("IY0", "iː", 2, .3, .4)] };
        var payload = JsonSerializer.SerializeToNode(Result() with { Words = [word], OverallScore = 85, Interpretation = info }, JsonSerializerOptions.Web)!;
        var phone = payload["words"]![0]!["phones"]![0]!;
        Assert.Null(phone["evidenceLimited"]);
        phone["evidenceLimited"] = true;
        var value = payload.Deserialize<SpeakingAssessment>(JsonSerializerOptions.Web)!;
        Assert.True(SpeakingScorerClient.IsValid(value, "We"));
        var saved = JsonSerializer.SerializeToNode(value, JsonSerializerOptions.Web)!;
        Assert.True(saved["words"]![0]!["phones"]![0]!["evidenceLimited"]?.GetValue<bool>() == true);
        Assert.False(SpeakingScorerClient.IsValid(value with { Interpretation = info with { FeedbackMode = "record_again" } }, "We"));
        Assert.False(SpeakingScorerClient.IsValid(value with { Words = [value.Words[0] with { Reason = "partial" }] }, "We"));
        phone["rawScore"] = 1.4;
        Assert.False(SpeakingScorerClient.IsValid(payload.Deserialize<SpeakingAssessment>(JsonSerializerOptions.Web)!, "We"));
    }

    [Fact]
    public void Rejects_inconsistent_scores_missing_words_and_invalid_timing()
    {
        var valid = Result();
        Assert.True(SpeakingScorerClient.IsValid(valid, "We."));
        Assert.False(SpeakingScorerClient.IsValid(valid with { OverallScore = 99 }, "We"));
        Assert.False(SpeakingScorerClient.IsValid(valid with { Coverage = .5 }, "We"));
        Assert.False(SpeakingScorerClient.IsValid(valid, "We call"));
        Assert.False(SpeakingScorerClient.IsValid(valid with { Words = [valid.Words[0] with { Phones = [new("W", "w", double.NaN, 0, 1)] }] }, "We"));
        Assert.False(SpeakingScorerClient.IsValid(valid with { Words = [valid.Words[0] with { Phones = [new("W", "w", 1, 0, 9)] }] }, "We"));
    }

    [Theory]
    [InlineData("../secret.wav")]
    [InlineData("x.wav")]
    [InlineData("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.wav/other")]
    public void Recording_paths_are_restricted_to_generated_names(string name) => Assert.False(SpeakingStorage.IsFileName(name));

    [Fact]
    public void Interpretation_preserves_legacy_scores_and_rejects_inconsistent_feedback_or_raw_values()
    {
        var original = Result();
        Assert.True(SpeakingScorerClient.IsValid(original, "We"));
        var info = new SpeakingInterpretation("cal1-test", "identity", 1.1, 1.5, true, .8, "normal", "speechocean762-supported-subset");
        var value = original with { Interpretation = info };
        Assert.True(SpeakingScorerClient.IsValid(value, "We"));
        Assert.False(SpeakingScorerClient.IsValid(value with { Interpretation = info with { PracticeThreshold = double.NaN } }, "We"));
        Assert.False(SpeakingScorerClient.IsValid(value with { Interpretation = info with { ReviewThreshold = .9 } }, "We"));
        Assert.False(SpeakingScorerClient.IsValid(value with { Interpretation = info with { FeedbackMode = "limited_coverage" } }, "We"));
        Assert.False(SpeakingScorerClient.IsValid(value with { Interpretation = info with { EvidenceScope = "all-vietnamese-learners" } }, "We"));
        Assert.True(SpeakingScorerClient.IsValid(value with { Interpretation = info with { FeedbackMode = "record_again" } }, "We"));
        var rawInvalid = value with { Words = [value.Words[0] with { Phones = [new("W", "w", 1, .1, .2, double.PositiveInfinity), new("IY0", "iː", 2, .3, .4, 2)] }] };
        Assert.False(SpeakingScorerClient.IsValid(rawInvalid, "We"));
    }

    [Fact]
    public void Recording_warning_accepts_word_feedback_only_for_fully_scored_words()
    {
        var original = Result();
        var info = new SpeakingInterpretation("cal1-test", "identity", 1.1, 1.5, true, .8, "record_again", "speechocean762-supported-subset");
        var supported = original.Words[0] with { FeedbackEligible = true };
        var result = original with { Words = [supported], Interpretation = info };
        Assert.True(SpeakingScorerClient.IsValid(result, "We"));
        Assert.False(SpeakingScorerClient.IsValid(result with { Interpretation = info with { FeedbackMode = "normal" } }, "We"));
        Assert.False(SpeakingScorerClient.IsValid(result with { Words = [supported with { Reason = "partial" }] }, "We"));
    }

    [Fact]
    public void Recording_diagnostics_are_optional_and_bounded_and_require_warning_mode()
    {
        var original = Result();
        var info = new SpeakingInterpretation("cal1-test", "identity", 1.1, 1.5, true, .8, "record_again", "speechocean762-supported-subset");
        var issue = new SpeakingRecordingIssue("phoneme_mismatch", 1, false, .6);
        var result = original with { Interpretation = info, RecordingIssue = issue };
        Assert.True(SpeakingScorerClient.IsValid(result, "We"));
        Assert.False(SpeakingScorerClient.IsValid(result with { Interpretation = info with { FeedbackMode = "normal" } }, "We"));
        Assert.False(SpeakingScorerClient.IsValid(result with { RecordingIssue = issue with { DurationSeconds = 2 } }, "We"));
        Assert.False(SpeakingScorerClient.IsValidRecordingIssue(issue with { Code = "claimed_transcript" }));
        Assert.False(SpeakingScorerClient.IsValidRecordingIssue(issue with { PhonemeEditRatio = double.NaN }));
        Assert.False(SpeakingScorerClient.IsValidRecordingIssue(issue with { PhonemeEditRatio = 1.01 }));
        Assert.False(SpeakingScorerClient.IsValidRecordingIssue(issue with { Code = "clipping", HasClipping = false }));
        Assert.True(SpeakingScorerClient.IsValidRecordingIssue(issue with { Code = "clipping", HasClipping = true }));
        Assert.False(SpeakingScorerClient.IsValid(result with { RecordingIssue = issue with { Code = "too_quiet" } }, "We"));
    }

    [Fact]
    public void Legacy_or_invalid_lesson_content_is_not_exposed_as_practice()
    {
        Assert.Null(SpeakingLessonService.ReadContent("not-json"));
        Assert.Null(SpeakingLessonService.ReadContent("{\"version\":1,\"speaking\":{\"sentences\":[null]}}"));
        Assert.Null(SpeakingLessonService.ReadContent("{\"version\":2,\"speaking\":{\"sentences\":[{\"text\":\"We\"}]}}"));
        Assert.NotNull(SpeakingLessonService.ReadContent("{\"version\":1,\"speaking\":{\"goals\":\"Practice\",\"sentences\":[{\"text\":\"We\"}]}}"));
    }

    [Fact]
    public async Task Wrong_file_content_is_rejected_even_with_wav_extension()
    {
        using var stream = new MemoryStream(new byte[100]);
        var file = new FormFile(stream, 0, stream.Length, "file", "recording.wav");
        await Assert.ThrowsAsync<SpeakingException>(() => SpeakingStorage.ReadWavAsync(file, default));
    }

    [Fact]
    public async Task Client_uses_server_reference_and_maps_rejection_without_fake_score()
    {
        var handler = new Handler();
        using var client = new HttpClient(handler) { BaseAddress = new Uri("http://localhost/") };
        var scorer = new SpeakingScorerClient(client);
        await scorer.ScoreAsync([1, 2, 3], "We", default);
        Assert.Contains("We", handler.Body);
        handler.Reject = true;
        var error = await Assert.ThrowsAsync<SpeakingException>(() => scorer.ScoreAsync([1], "We", default));
        Assert.Equal(400, error.Status);
        Assert.Equal("phoneme_mismatch", error.RecordingIssue?.Code);
        Assert.Equal(.8, error.RecordingIssue?.PhonemeEditRatio);
        handler.RejectionBody = "{\"title\":\"Ghi lại\",\"recordingIssue\":{\"code\":\"phoneme_mismatch\",\"phonemeEditRatio\":8}}";
        error = await Assert.ThrowsAsync<SpeakingException>(() => scorer.ScoreAsync([1], "We", default));
        Assert.Null(error.RecordingIssue);
        Assert.Equal("Ghi lại", error.Message);
        handler.RejectionBody = "null";
        error = await Assert.ThrowsAsync<SpeakingException>(() => scorer.ScoreAsync([1], "We", default));
        Assert.Equal(400, error.Status);
    }
    private sealed class Handler : HttpMessageHandler
    {
        public bool Reject; public string Body = "";
        public string RejectionBody = "{\"title\":\"Ghi lại\",\"recordingIssue\":{\"code\":\"phoneme_mismatch\",\"durationSeconds\":1,\"hasClipping\":false,\"phonemeEditRatio\":0.8}}";
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken ct)
        {
            Body = await request.Content!.ReadAsStringAsync(ct);
            return Reject ? new(HttpStatusCode.UnprocessableEntity) { Content = new StringContent(RejectionBody, Encoding.UTF8, "application/json") }
                : new(HttpStatusCode.OK) { Content = JsonContent.Create(Result()) };
        }
    }
}
