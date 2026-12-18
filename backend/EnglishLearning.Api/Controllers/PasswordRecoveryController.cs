using System.Net.Mail;
using EnglishLearning.Api.Authentication;
using EnglishLearning.Api.Contracts;
using EnglishLearning.Api.Data;
using EnglishLearning.Api.Entities;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Identity;
using Microsoft.AspNetCore.Mvc;
using Microsoft.AspNetCore.RateLimiting;
using Microsoft.EntityFrameworkCore;

namespace EnglishLearning.Api.Controllers;

[ApiController]
[Route("api/v1/auth")]
[AllowAnonymous]
[EnableRateLimiting("PasswordRecovery")]
[ResponseCache(NoStore = true, Location = ResponseCacheLocation.None)]
public sealed class PasswordRecoveryController(EnglishLearningDbContext db, IPasswordHasher<User> passwords,
    PasswordResetMail mail, PasswordResetTokens tokens, RefreshSessions sessions, TimeProvider clock) : ControllerBase
{
    [HttpPost("forgot-password")]
    [RequestSizeLimit(4096)]
    public IActionResult ForgotPassword(ForgotPasswordRequest request)
    {
        if (!MailAddress.TryCreate(request.Email, out var address) || address.Address != request.Email)
            return BadRequest(new { code = "invalid_email" });

        if (!mail.TryEnqueue(request.Email))
            return StatusCode(StatusCodes.Status503ServiceUnavailable, new { code = "email_unavailable" });

        return Accepted();
    }

    [HttpPost("reset-password")]
    [RequestSizeLimit(8192)]
    public async Task<IActionResult> ResetPassword(ResetPasswordRequest request, CancellationToken cancellationToken)
    {
        var ticket = tokens.Read(request.Token);
        if (ticket is null) return InvalidLink();

        var user = await db.Users.SingleOrDefaultAsync(u => u.UserId == ticket.UserId && u.IsActive, cancellationToken);
        if (user is null || user.AuthVersion != ticket.AuthVersion || user.Email != ticket.Email ||
            string.IsNullOrEmpty(user.PasswordHash)) return InvalidLink();

        if (passwords.VerifyHashedPassword(user, user.PasswordHash, request.NewPassword) != PasswordVerificationResult.Failed)
            return BadRequest(new { code = "same_password" });

        user.PasswordHash = passwords.HashPassword(user, request.NewPassword);
        user.UpdatedAt = clock.GetUtcNow().UtcDateTime;
        // AuthVersion is an EF concurrency token. Only one redemption can win, even across API instances.
        user.AuthVersion = checked(user.AuthVersion + 1);
        try { await db.SaveChangesAsync(cancellationToken); }
        catch (DbUpdateConcurrencyException) { return InvalidLink(); }
        sessions.RevokeUserSessions(user.UserId);
        return NoContent();
    }

    private BadRequestObjectResult InvalidLink() => BadRequest(new { code = "invalid_reset_link" });
}
