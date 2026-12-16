using System.ComponentModel.DataAnnotations;
using System.Text.Json.Serialization;

namespace EnglishLearning.Api.Contracts;

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed class SubmitWritingRequest
{
    [StringLength(100)] public string? TaskId { get; init; }
    [StringLength(64)] public string? TaskVersion { get; init; }
    [Range(1, int.MaxValue)] public int? ParentSubmissionId { get; init; }
    public Guid? RequestId { get; init; }
    [StringLength(500)]
    public string? Topic { get; init; }

    [Required(ErrorMessage = "Vui lòng nhập bài viết.")]
    [StringLength(12000, MinimumLength = 1)]
    public string OriginalText { get; init; } = string.Empty;

    public bool Corrections { get; init; }
}

public sealed record WritingExplanation(string Category, string Original, string Suggestion,
    string Message, string TemplateVersion);
public sealed record WritingSuggestion(string Original, string Suggestion, WritingExplanation[]? Explanations = null,
    int? SourceStart = null, int? SourceEnd = null);
public sealed record WritingProvenance(string? CefrRun = null, string? CefrAdapterSha256 = null,
    string? GecRun = null, string? GecAdapterSha256 = null, string? ExplanationVersion = null,
    string? GuardVersion = null, string? InputPolicyVersion = null, string? Provider = null);
public sealed record WritingGecCoverage(
    [property: JsonRequired] int TotalBodySentences,
    [property: JsonRequired] int Changed,
    [property: JsonRequired] int Unchanged,
    [property: JsonRequired] int Rejected,
    [property: JsonRequired] int InputOverBudget,
    [property: JsonRequired] int Incomplete,
    [property: JsonRequired] int SentenceLimit,
    int? SentenceProcessingLimit = null);
public sealed record WritingFeedbackItem(string Criterion, string Quote, string Comment, string Action,
    int? SuggestionIndex = null);
public sealed record WritingFeedback(string Status, WritingFeedbackItem[] Items, string Message,
    string? ModelId = null, string? ModelSha256 = null, string? PromptVersion = null);
/// <summary>Prompt relevance (0-5) from Gemini; only for library tasks.</summary>
public sealed record WritingRelevancePoint(string Point, bool Covered, string? Evidence);
public sealed record WritingRelevance(int Score, bool OffTopic, double TopicSimilarity, int? PointsCovered, int? PointsTotal,
    WritingRelevancePoint[] Points, string[] Keywords, string ThresholdsVersion, string Model);
public sealed record WritingAnalysis(string Cefr, string? CorrectedText,
    WritingSuggestion[] Errors, string[] Warnings, WritingProvenance? Provenance = null,
    WritingFeedback? Feedback = null, WritingGecCoverage? GecCoverage = null,
    WritingTaskSnapshot? Task = null, WritingPractice? Practice = null, WritingRelevance? Relevance = null,
    WritingUpgrade[]? Upgrades = null);
/// <summary>
/// Gemini API advice for writing an already-correct part better (grammar range, vocabulary, cohesion). Never
/// applied to the essay and never counted as an error. <c>Term</c> is the word or phrase worth learning (vocabulary only).
/// </summary>
public sealed record WritingUpgrade(string Original, string Suggestion, string Kind, string? Level, string? Term,
    string Message, int SourceStart, int SourceEnd);
public sealed record WritingSubmissionResponse(int SubmissionId, string? Topic, string OriginalText,
    string CefrLevel, string? CorrectedText, WritingSuggestion[] Errors, string[] Warnings, DateTime CreatedAt,
    WritingProvenance? Provenance = null, WritingFeedback? Feedback = null,
    WritingGecCoverage? GecCoverage = null, WritingTaskSnapshot? Task = null,
    int? PracticeRootId = null, int? ParentSubmissionId = null, int? VersionNumber = null,
    int? ParentVersionNumber = null, string? TargetCefr = null, bool TargetRecorded = false,
    WritingRelevance? Relevance = null, WritingUpgrade[]? Upgrades = null);

public sealed record WritingTaskSnapshot(string Id, string Version, string Title, string Prompt,
    string Level, string Genre, string Topic, int MinWords, int MaxWords, string WordMode,
    string[] Requirements, string SourceSha256, string SourcePromptSha256, string ReviewStatus);
public sealed record WritingTaskCatalogue(WritingTaskSnapshot[] Items, string Version, int SourceCount);
public sealed record WritingPractice(int? RootSubmissionId, int? ParentSubmissionId,
    int? VersionNumber = null, int? ParentVersionNumber = null, string? TargetCefr = null,
    string? RequestId = null, string? RequestHash = null);
public sealed record WritingPracticeItem(int PracticeRootId, int LatestSubmissionId, int SubmissionCount,
    string? Topic, string CefrLevel, DateTime CreatedAt);
public sealed record WritingPractices(WritingPracticeItem[] Items, int? NextBeforeId);
public sealed record WritingPracticeDeleted(int PracticeRootId, int DeletedSubmissions);
/// <summary>Counts of the learner's own saved Writing activity; no score is derived from them.</summary>
public sealed record WritingPracticeSummary(int Rounds, int Submissions, int RevisedRounds, int Tasks, DateTime? LastSubmittedAt);
public sealed record WritingRoundCounts(int Rounds, int Submissions, int RevisedRounds, DateTime? LastSubmittedAt);

[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed class WritingPreflightRequest
{
    [Required(ErrorMessage = "Vui lòng nhập bài viết.")]
    [StringLength(12000, MinimumLength = 1)]
    public string OriginalText { get; init; } = string.Empty;
    public bool Corrections { get; init; }
}

public sealed record WritingCapabilities(
    [property: JsonRequired] string Status,
    [property: JsonRequired] bool CorrectionsEnabled,
    [property: JsonRequired] bool FeedbackEnabled,
    [property: JsonRequired] string FeedbackStatus,
    [property: JsonRequired] int? CefrLimit,
    [property: JsonRequired] int? GecInputLimit,
    [property: JsonRequired] int? GecSentenceLimit,
    [property: JsonRequired] bool Busy,
    // Sent by AI services that load the relevance model; older services omit it.
    bool? RelevanceEnabled = null);
public sealed record WritingPreflightSentence(
    [property: JsonRequired] int Index, [property: JsonRequired] int Start,
    [property: JsonRequired] int End, [property: JsonRequired] int Tokens, [property: JsonRequired] string Status);
public sealed record WritingPreflight(
    [property: JsonRequired] int CefrTokens, [property: JsonRequired] int CefrLimit,
    [property: JsonRequired] bool CanAnalyze, [property: JsonRequired] bool CorrectionsEnabled,
    [property: JsonRequired] int? GecInputLimit, [property: JsonRequired] int GecSentenceLimit,
    [property: JsonRequired] WritingPreflightSentence[] Sentences,
    WritingInputAssessment? InputAssessment = null);
public sealed record WritingInputAssessment(string Status, string[] Reasons, string[] Warnings, string PolicyVersion);
public sealed record WritingHistoryItem(int SubmissionId, string? Topic, string CefrLevel,
    DateTime CreatedAt, string Preview, int? VersionNumber = null, int? ParentSubmissionId = null,
    int? ParentVersionNumber = null, string? TargetCefr = null, bool TargetRecorded = false);
public sealed record WritingHistory(WritingHistoryItem[] Items, int? NextBeforeId);
