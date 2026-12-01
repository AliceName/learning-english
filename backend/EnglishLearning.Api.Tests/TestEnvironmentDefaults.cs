using System.Runtime.CompilerServices;

namespace EnglishLearning.Api.Tests;

internal static class TestEnvironmentDefaults
{
    /// <summary>
    /// Integration tests run as "Development", so they also read the developer's user-secrets. Keep the Writing API
    /// budget at zero in this process so a developer key can never send test essays to Gemini. API client unit tests
    /// supply their own in-memory handlers and budgets.
    /// </summary>
    [ModuleInitializer]
    internal static void DisableExternalWritingCalls() => Environment.SetEnvironmentVariable("WritingAi__Api__CallsPerDay", "0");
}
