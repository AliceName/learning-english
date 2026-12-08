namespace EnglishLearning.Api.Services;

internal static class DictionaryRetryAfter
{
    public static int Seconds(HttpResponseMessage response)
    {
        var header = response.Headers.RetryAfter;
        var delay = header?.Delta ?? (header?.Date - DateTimeOffset.UtcNow);
        return delay is { } value ? (int)Math.Clamp(Math.Ceiling(value.TotalSeconds), 1, int.MaxValue) : 10;
    }
}
