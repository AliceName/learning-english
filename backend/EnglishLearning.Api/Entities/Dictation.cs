namespace EnglishLearning.Api.Entities;

/// <summary>One checked dictation sentence. The sentence is identified by the SHA-256 of its displayed text.</summary>
public sealed class DictationAttempt
{
    public int AttemptId { get; set; }
    public int UserId { get; set; }
    public required string CefrLevel { get; set; }
    public required byte[] SentenceHash { get; set; }
    public int CorrectWords { get; set; }
    public int TotalWords { get; set; }
    public DateTime SubmittedAtUtc { get; set; }
}

/// <summary>Pre-generated audio for a dictation sentence in one voice, stored through the course media storage.</summary>
public sealed class DictationAudio
{
    public required byte[] SentenceHash { get; set; }
    public required string Voice { get; set; }
    public required string AudioUrl { get; set; }
    public DateTime CreatedAtUtc { get; set; }
}
