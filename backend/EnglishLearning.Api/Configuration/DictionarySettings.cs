using System.ComponentModel.DataAnnotations;

namespace EnglishLearning.Api.Configuration;

public sealed class DictionarySettings
{
    [Range(1, 30)] public int TotalTimeoutSeconds { get; set; } = 10;
    [Range(1, 10)] public int MongoTimeoutSeconds { get; set; } = 2;
    [Range(1, 10)] public int ExternalApiTimeoutSeconds { get; set; } = 3;
    [Range(1, 30)] public int GeminiTimeoutSeconds { get; set; } = 7;
    [Range(1, 60)] public int CallsPerUserPerMinute { get; set; } = 6;
    [Range(1, 10000)] public int QueueLimit { get; set; } = 1000;
    public bool EnableGeminiFallback { get; set; } = true;
    public bool EnableAiPersistence { get; set; } = true;
    public bool EnableTextToSpeechFallback { get; set; } = true;
    [Range(1, 10)] public int AudioTimeoutSeconds { get; set; } = 3;
    [Required, RegularExpression(@"gemini-[a-zA-Z0-9._-]+")] public string Model { get; set; } = "gemini-3.5-flash-lite";
    [Required, RegularExpression(@"[A-Za-z][A-Za-z0-9_]{0,80}")] public string AiCollectionName { get; set; } = "AIVocabularyEntries";
}
