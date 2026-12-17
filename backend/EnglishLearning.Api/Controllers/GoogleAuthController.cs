using System.IdentityModel.Tokens.Jwt;
using System.Security.Claims;
using System.Security.Cryptography;
using System.Text;
using EnglishLearning.Api.Authentication;
using EnglishLearning.Api.Contracts;
using EnglishLearning.Api.Data;
using EnglishLearning.Api.Entities;
using EnglishLearning.Api.Services;
using Microsoft.Data.SqlClient;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Identity;
using Microsoft.AspNetCore.Mvc;
using Microsoft.AspNetCore.Mvc.Filters;
using Microsoft.AspNetCore.RateLimiting;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Options;

namespace EnglishLearning.Api.Controllers;

[ApiController]
[Authorize]
[Route("api/v1")]
[EnableRateLimiting("GoogleAuth")]
[RequestSizeLimit(16 * 1024)]
[ResponseCache(NoStore = true, Location = ResponseCacheLocation.None)]
public sealed class GoogleAuthController(
    IOptionsSnapshot<GoogleAuthOptions> settings, GoogleChallenges challenges,
    IGoogleIdentityVerifier verifier, GoogleAccounts accounts,
    EnglishLearningDbContext db, IPasswordHasher<User> passwords, LoginAttemptLimiter attempts,
    RefreshSessions sessions, JwtTokenService tokens, ILogger<GoogleAuthController> logger) : Controller
{
    private readonly GoogleAuthOptions options = settings.Value;

    public override async Task OnActionExecutionAsync(ActionExecutingContext context, ActionExecutionDelegate next)
    {
        if (!options.Enabled)
        {
            if (options.Mode != "Off")
                logger.LogWarning("Google sign-in is disabled. Check the mode and client ID.");
            context.Result = Failure(503, "disabled");
            return;
        }
        var result = await next();
        if (result.Exception is null || result.ExceptionHandled) return;
        switch (result.Exception)
        {
            case DbUpdateConcurrencyException:
            case DbUpdateException { InnerException: SqlException { Number: 2601 or 2627 } }:
                result.Result = Failure(409, "conflict");
                break;
            case OperationCanceledException when HttpContext.RequestAborted.IsCancellationRequested:
                result.Result = StatusCode(499);
                break;
            default:
                // Provider and SQL exceptions can contain credentials or account data.
                logger.LogWarning("Google authentication unavailable ({ErrorType})", result.Exception.GetType().Name);
                result.Result = Failure(503, "unavailable");
                break;
        }
        result.ExceptionHandled = true;
    }

    [AllowAnonymous, HttpPost("auth/google/challenge")]
    public IActionResult SignInChallenge() => Issue(null);

    [AllowAnonymous, HttpPost("auth/google")]
    public async Task<IActionResult> SignIn(GoogleCredentialRequest request, CancellationToken ct)
    {
        if (!challenges.Consume(request.Nonce, request.Binding, options.ClientId, null))
            return Failure(401, "expired");
        var identity = await verifier.VerifyAsync(request.Credential, options.ClientId, request.Nonce, ct);
        if (identity is null) return Failure(401, "invalid");

        var digest = SHA256.HashData(Encoding.UTF8.GetBytes(identity.Subject));
        using var attempt = attempts.Attempt("google:" + Convert.ToHexString(digest));
        if (!attempt.IsAcquired) return Failure(429, "limited");

        var (user, error) = await accounts.ResolveAsync(identity, request, options, ct);
        if (user is null) return Failure(403, error!);
        ct.ThrowIfCancellationRequested();
        var session = tokens.StartSession(user, sessions, request.PreviousRefreshToken);
        return session is null ? Failure(503, "unavailable") : Ok(session);
    }

    [HttpPost("account/google/status")]
    public async Task<IActionResult> Status(CancellationToken ct)
    {
        var current = await CurrentAccount(ct);
        if (current is null) return Failure(403, "denied");
        var user = current.Value.User;
        return Ok(new { linked = user.GoogleSubject != null, canLink = options.CanLink, hasPassword = user.PasswordHash != null });
    }

    [HttpPost("account/google/challenge")]
    public async Task<IActionResult> LinkChallenge(CancellationToken ct)
    {
        if (!options.CanLink) return Failure(403, "disabled");
        var account = await CurrentAccount(ct);
        return account is null ? Failure(403, "denied") : Issue(account.Value.Session);
    }

    [HttpPost("account/google/link")]
    public async Task<IActionResult> Link(GoogleCredentialRequest request, CancellationToken ct)
    {
        if (!options.CanLink) return Failure(403, "disabled");
        var account = await CurrentAccount(ct);
        if (account is null) return Failure(403, "denied");
        var (user, session) = account.Value;
        if (!challenges.Consume(request.Nonce, request.Binding, options.ClientId, session))
            return Failure(401, "expired");
        var failure = VerifyPassword(user, request.Password);
        if (failure != null) return failure;

        var identity = await verifier.VerifyAsync(request.Credential, options.ClientId, request.Nonce, ct);
        if (identity is null) return Failure(401, "invalid");
        if (!string.Equals(identity.Email, user.Email, StringComparison.OrdinalIgnoreCase))
            return Failure(409, "conflict");
        if (user.GoogleSubject == identity.Subject) return NoContent();
        if (user.GoogleSubject != null || await db.Users.AnyAsync(u => u.GoogleSubject == identity.Subject, ct))
            return Failure(409, "conflict");
        user.GoogleSubject = identity.Subject;
        return await accounts.SaveMethodAsync(user, session, ct)
            ? NoContent() : Failure(409, "conflict");
    }

    [HttpPost("account/google/unlink")]
    public async Task<IActionResult> Unlink(GoogleUnlinkRequest request, CancellationToken ct)
    {
        var account = await CurrentAccount(ct);
        if (account is null) return Failure(403, "denied");
        var (user, session) = account.Value;
        var failure = VerifyPassword(user, request.Password);
        if (failure != null) return failure;
        if (user.GoogleSubject is null) return NoContent();
        user.GoogleSubject = null;
        return await accounts.SaveMethodAsync(user, session, ct)
            ? NoContent() : Failure(409, "conflict");
    }

    [HttpPost("account/google/password/challenge")]
    public async Task<IActionResult> PasswordChallenge(CancellationToken ct)
    {
        var account = await CurrentAccount(ct);
        if (account is null || account.Value.User is not { PasswordHash: null, GoogleSubject: not null })
            return Failure(403, "denied");
        return Issue(account.Value.Session with { SetPassword = true });
    }

    [HttpPost("account/google/password")]
    public async Task<IActionResult> SetFirstPassword(GoogleCredentialRequest request, CancellationToken ct)
    {
        var account = await CurrentAccount(ct);
        if (account is null) return Failure(403, "denied");
        var (user, session) = account.Value;
        if (user.GoogleSubject is null || user.PasswordHash != null) return Failure(409, "conflict");
        if (!challenges.Consume(request.Nonce, request.Binding, options.ClientId, session with { SetPassword = true }))
            return Failure(401, "expired");
        if (string.IsNullOrWhiteSpace(request.Password) || request.Password.Length < 8 ||
            request.Password != request.ConfirmPassword) return Failure(400, "new_password");
        var identity = await verifier.VerifyAsync(request.Credential, options.ClientId, request.Nonce, ct);
        if (identity?.Subject != user.GoogleSubject) return Failure(401, "invalid");
        user.PasswordHash = passwords.HashPassword(user, request.Password);
        return await accounts.SaveMethodAsync(user, session, ct)
            ? NoContent() : Failure(409, "conflict");
    }

    private IActionResult Issue(GoogleSession? session)
    {
        var challenge = challenges.Issue(options.ClientId, session);
        return challenge is null ? Failure(429, "limited") : Ok(new
        {
            challenge.ClientId, challenge.Nonce, challenge.Binding, challenge.ExpiresAt,
            canRegister = session is null && options.CanRegister
        });
    }

    private async Task<(User User, GoogleSession Session)?> CurrentAccount(CancellationToken ct)
    {
        if (!int.TryParse(User.FindFirstValue(JwtRegisteredClaimNames.Sub), out var id) || !options.Allows(id) ||
            !int.TryParse(User.FindFirstValue(JwtTokenService.VersionClaim), out var version) ||
            !Guid.TryParseExact(User.FindFirstValue(RefreshSessions.SessionClaim), "N", out var sid)) return null;
        var user = await db.Users.SingleOrDefaultAsync(u => u.UserId == id && u.AuthVersion == version, ct);
        if (user is not { IsActive: true, Role: UserRoles.User }) return null;
        return (user, new GoogleSession(id, version, sid));
    }

    private IActionResult? VerifyPassword(User user, string? password)
    {
        using var attempt = attempts.Attempt(user.Email);
        if (!attempt.IsAcquired) return Failure(429, "limited");
        if (string.IsNullOrEmpty(password) || string.IsNullOrEmpty(user.PasswordHash)) return Failure(400, "password");
        try
        {
            if (passwords.VerifyHashedPassword(user, user.PasswordHash, password) != PasswordVerificationResult.Failed)
                return null;
        }
        catch (Exception error) when (error is ArgumentException or FormatException) { }
        return Failure(400, "password");
    }

    private ObjectResult Failure(int status, string code) => StatusCode(status, new { code });
}
