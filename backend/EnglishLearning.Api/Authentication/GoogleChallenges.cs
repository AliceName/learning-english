using System.Security.Cryptography;
using Microsoft.AspNetCore.WebUtilities;

namespace EnglishLearning.Api.Authentication;

public sealed record GoogleSession(int UserId, int Version, Guid SessionId, bool SetPassword = false);
public sealed record GoogleChallenge(string ClientId, string Nonce, string Binding, DateTimeOffset ExpiresAt);

/// <summary>A challenge without a LEWA session is for sign-in only. Keep this on the same instance as RefreshSessions.</summary>
public sealed class GoogleChallenges(TimeProvider clock)
{
    private sealed record Entry(string ClientId, byte[] Secret, GoogleSession? Account, DateTimeOffset ExpiresAt);
    private readonly Dictionary<string, Entry> pending = new(StringComparer.Ordinal);
    private readonly Queue<(string Nonce, DateTimeOffset Deadline)> deadlines = new();
    private readonly object gate = new();

    public GoogleChallenge? Issue(string clientId, GoogleSession? account)
    {
        lock (gate)
        {
            var now = clock.GetUtcNow();
            while (deadlines.TryPeek(out var first) && first.Deadline <= now)
                pending.Remove(deadlines.Dequeue().Nonce);
            if (deadlines.Count >= 10000) return null;

            var nonce = WebEncoders.Base64UrlEncode(RandomNumberGenerator.GetBytes(32));
            var secret = RandomNumberGenerator.GetBytes(32);
            var expires = now.AddMinutes(5);
            pending.Add(nonce, new Entry(clientId, secret, account, expires));
            deadlines.Enqueue((nonce, expires));
            return new GoogleChallenge(clientId, nonce, WebEncoders.Base64UrlEncode(secret), expires);
        }
    }

    public bool Consume(string nonce, string binding, string clientId, GoogleSession? account)
    {
        if (nonce.Length != 43 || binding.Length != 43) return false;
        lock (gate)
        {
            if (!pending.TryGetValue(nonce, out var entry) || entry.Account != account ||
                entry.ExpiresAt <= clock.GetUtcNow() || entry.ClientId != clientId) return false;
            var expected = WebEncoders.Base64UrlEncode(entry.Secret);
            return CryptographicOperations.FixedTimeEquals(
                System.Text.Encoding.UTF8.GetBytes(binding), System.Text.Encoding.UTF8.GetBytes(expected))
                && pending.Remove(nonce);
        }
    }
}
