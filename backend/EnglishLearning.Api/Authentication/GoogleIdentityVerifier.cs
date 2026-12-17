using System.ComponentModel.DataAnnotations;
using Google.Apis.Auth;

namespace EnglishLearning.Api.Authentication;

public sealed record GoogleIdentity(string Subject, string Email, string? Name = null, string? HostedDomain = null)
{
    public bool CanRegister => Email.EndsWith("@gmail.com", StringComparison.OrdinalIgnoreCase) ||
        !string.IsNullOrWhiteSpace(HostedDomain);
}

public interface IGoogleIdentityVerifier
{
    Task<GoogleIdentity?> VerifyAsync(string credential, string clientId, string nonce, CancellationToken cancellationToken);
}

public sealed class GoogleIdentityVerifier(TimeProvider clock, Google.Apis.Http.IHttpClientFactory? certificateClient = null) : IGoogleIdentityVerifier
{
    public async Task<GoogleIdentity?> VerifyAsync(string credential, string clientId, string nonce, CancellationToken cancellationToken)
    {
        try
        {
            var payload = await GoogleJsonWebSignature.ValidateAsync(credential,
                new GoogleJsonWebSignature.ValidationSettings { Audience = [clientId], HttpClientFactory = certificateClient })
                .WaitAsync(TimeSpan.FromSeconds(8), cancellationToken);
            return ReadVerifiedPayload(payload, clientId, nonce);
        }
        catch (Exception error) when (error is InvalidJwtException or FormatException or ArgumentException or Newtonsoft.Json.JsonException)
        {
            return null;
        }
    }

    private GoogleIdentity? ReadVerifiedPayload(GoogleJsonWebSignature.Payload payload, string clientId, string nonce)
    {
        var now = clock.GetUtcNow().ToUnixTimeSeconds();
        if (payload.Issuer is not ("accounts.google.com" or "https://accounts.google.com") ||
            payload.AudienceAsList?.SequenceEqual([clientId]) != true ||
            payload.ExpirationTimeSeconds is not long expires || expires <= now ||
            payload.IssuedAtTimeSeconds is not long issued || issued > now + 30 || issued < now - 330 ||
            payload.Nonce != nonce || !payload.EmailVerified ||
            string.IsNullOrWhiteSpace(payload.Subject) || payload.Subject.Length > 255 ||
            payload.Subject.Any(c => c < '!' || c > '~') ||
            string.IsNullOrWhiteSpace(payload.Email) || payload.Email.Length > 255 ||
            payload.Email.Any(char.IsWhiteSpace) || !new EmailAddressAttribute().IsValid(payload.Email))
            return null;

        return new GoogleIdentity(payload.Subject, payload.Email.ToLowerInvariant(), payload.Name?.Trim(), payload.HostedDomain);
    }
}
