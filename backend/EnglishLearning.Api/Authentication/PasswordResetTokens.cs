using System.Security.Cryptography;
using System.Text.Json;
using EnglishLearning.Api.Entities;
using Microsoft.AspNetCore.DataProtection;

namespace EnglishLearning.Api.Authentication;

public sealed class PasswordResetTokens(IDataProtectionProvider protection, TimeProvider clock)
{
    public const int LifetimeMinutes = 15;
    private readonly IDataProtector protector = protection.CreateProtector("EnglishLearning.PasswordReset.v1");
    public sealed record Ticket(int UserId, string Email, int AuthVersion, DateTimeOffset ExpiresAt);

    public string Issue(User user) => protector.Protect(JsonSerializer.Serialize(
        new Ticket(user.UserId, user.Email, user.AuthVersion, clock.GetUtcNow().AddMinutes(LifetimeMinutes))));

    public Ticket? Read(string token)
    {
        try
        {
            var ticket = JsonSerializer.Deserialize<Ticket>(protector.Unprotect(token));
            return ticket?.ExpiresAt > clock.GetUtcNow() ? ticket : null;
        }
        catch (Exception error) when (error is CryptographicException or FormatException or JsonException)
        {
            return null;
        }
    }
}
