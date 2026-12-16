using System.Globalization;
using System.IdentityModel.Tokens.Jwt;
using System.Security.Claims;
using System.Threading.RateLimiting;
using EnglishLearning.Api.Authentication;
using EnglishLearning.Api.Contracts;
using EnglishLearning.Api.Data;
using EnglishLearning.Api.Services;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Data.SqlClient;
using Microsoft.EntityFrameworkCore;

namespace EnglishLearning.Api.Controllers;

[ApiController]
[Route("api/v1/auth")]
[Tags("Authentication")]
[Produces("application/json")]
public sealed class AuthController(
    RegistrationService registrationService,
    LoginService loginService,
    JwtTokenService tokenService,
    RefreshSessions refreshSessions,
    LoginAttemptLimiter loginAttemptLimiter,
    EnglishLearningDbContext dbContext,
    LearningActivityService learningActivity,
    ILogger<AuthController> logger) : ControllerBase
{
    [AllowAnonymous]
    [HttpPost("register")]
    [RequestSizeLimit(16 * 1024)]
    [ProducesResponseType<RegistrationResponse>(StatusCodes.Status201Created)]
    [ProducesResponseType<ValidationProblemDetails>(StatusCodes.Status400BadRequest)]
    [ProducesResponseType<ValidationProblemDetails>(StatusCodes.Status409Conflict)]
    [ProducesResponseType<ProblemDetails>(StatusCodes.Status413PayloadTooLarge)]
    [ProducesResponseType<ProblemDetails>(StatusCodes.Status503ServiceUnavailable)]
    public async Task<ActionResult<RegistrationResponse>> Register(
        RegisterRequest request, CancellationToken cancellationToken)
    {
        try
        {
            var user = await registrationService.RegisterAsync(request, cancellationToken);
            if (user is null)
            {
                return Conflict(new ValidationProblemDetails(new Dictionary<string, string[]>
                {
                    ["email"] = ["Địa chỉ email này đã được đăng ký."]
                })
                {
                    Status = StatusCodes.Status409Conflict,
                    Title = "Không thể tạo tài khoản."
                });
            }

            return StatusCode(StatusCodes.Status201Created, new RegistrationResponse(
                "Tạo tài khoản thành công.",
                new RegisteredUser(user.UserId, user.Email, user.FullName, user.TargetLevel, user.CreatedAt, user.Role)));
        }
        catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested)
        {
            return StatusCode(StatusCodes.Status499ClientClosedRequest);
        }
        catch (Exception error) when (error is SqlException or DbUpdateException or OperationCanceledException)
        {
            logger.LogError(error, "Database request failed during account registration.");
            return Problem(statusCode: StatusCodes.Status503ServiceUnavailable,
                title: "Chưa thể tạo tài khoản.",
                detail: "Hệ thống đang bận. Vui lòng thử lại sau.");
        }
    }

    [AllowAnonymous]
    [HttpPost("login")]
    [RequestSizeLimit(16 * 1024)]
    [ProducesResponseType<LoginResponse>(StatusCodes.Status200OK)]
    [ProducesResponseType<ValidationProblemDetails>(StatusCodes.Status400BadRequest)]
    [ProducesResponseType<ProblemDetails>(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType<ProblemDetails>(StatusCodes.Status403Forbidden)]
    [ProducesResponseType<ProblemDetails>(StatusCodes.Status413PayloadTooLarge)]
    [ProducesResponseType<ProblemDetails>(StatusCodes.Status429TooManyRequests)]
    [ProducesResponseType<ProblemDetails>(StatusCodes.Status503ServiceUnavailable)]
    public async Task<ActionResult<LoginResponse>> Login(LoginRequest request, CancellationToken cancellationToken)
    {
        Response.Headers.CacheControl = "no-store";
        Response.Headers.Pragma = "no-cache";
        using var attempt = loginAttemptLimiter.Attempt(request.Email);
        if (!attempt.IsAcquired)
        {
            if (attempt.TryGetMetadata(MetadataName.RetryAfter, out var retryAfter))
                Response.Headers.RetryAfter = Math.Ceiling(retryAfter.TotalSeconds).ToString(CultureInfo.InvariantCulture);
            return Problem(statusCode: StatusCodes.Status429TooManyRequests,
                title: "Bạn đã thử đăng nhập quá nhiều lần.", detail: "Vui lòng đợi một phút rồi thử lại.");
        }
        try
        {
            var user = await loginService.AuthenticateAsync(request, cancellationToken);
            cancellationToken.ThrowIfCancellationRequested();
            if (user is null)
                return Problem(statusCode: StatusCodes.Status401Unauthorized,
                    title: "Đăng nhập không thành công.", detail: "Email hoặc mật khẩu không chính xác.");
            if (!request.UseRefreshSession) return Ok(tokenService.CreateToken(user));

            var session = refreshSessions.Create(user.UserId, user.AuthVersion);
            if (session is null) return Problem(statusCode: 503, title: "Chưa thể mở phiên đăng nhập. Vui lòng thử lại sau.");
            if (request.PreviousRefreshToken is not null) refreshSessions.Revoke(request.PreviousRefreshToken);
            return Ok(tokenService.CreateToken(user, session));
        }
        catch (AccountLockedException)
        {
            return Problem(statusCode: StatusCodes.Status403Forbidden,
                title: "Tài khoản đã bị khóa.", detail: "Vui lòng liên hệ quản trị viên để được hỗ trợ.");
        }
        catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested)
        {
            return StatusCode(StatusCodes.Status499ClientClosedRequest);
        }
        catch (Exception error) when (error is SqlException or DbUpdateException or OperationCanceledException)
        {
            logger.LogError(error, "Database request failed during login.");
            return Problem(statusCode: StatusCodes.Status503ServiceUnavailable,
                title: "Chưa thể đăng nhập.", detail: "Hệ thống đang bận. Vui lòng thử lại sau.");
        }
    }

    [AllowAnonymous]
    [HttpPost("refresh")]
    [RequestSizeLimit(1024)]
    [ProducesResponseType<LoginResponse>(StatusCodes.Status200OK)]
    public async Task<ActionResult<LoginResponse>> Refresh(RefreshRequest request, CancellationToken cancellationToken)
    {
        Response.Headers.CacheControl = "no-store";
        var userId = refreshSessions.FindUser(request.RefreshToken);
        if (userId is null) return Unauthorized();

        try
        {
            var user = await dbContext.Users.AsNoTracking().SingleOrDefaultAsync(
                item => item.UserId == userId.Value && item.IsActive, cancellationToken);
            if (user is null)
            {
                refreshSessions.Revoke(request.RefreshToken);
                return Unauthorized();
            }

            cancellationToken.ThrowIfCancellationRequested();
            var session = refreshSessions.Rotate(request.RefreshToken, user.UserId, user.AuthVersion);
            if (session is null) return Unauthorized();
            return Ok(tokenService.CreateToken(user, session));
        }
        catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested)
        {
            return StatusCode(StatusCodes.Status499ClientClosedRequest);
        }
        catch (Exception error) when (error is SqlException or OperationCanceledException)
        {
            logger.LogError(error, "Database request failed during session refresh.");
            return Problem(statusCode: 503, title: "Chưa thể gia hạn phiên. Vui lòng thử lại.");
        }
    }

    [AllowAnonymous]
    [HttpPost("logout")]
    [RequestSizeLimit(1024)]
    public IActionResult Logout(RefreshRequest request)
    {
        Response.Headers.CacheControl = "no-store";
        refreshSessions.Revoke(request.RefreshToken);
        return NoContent();
    }

    [Authorize]
    [HttpPut("me")]
    [RequestSizeLimit(16 * 1024)]
    [ProducesResponseType<CurrentUserResponse>(StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType<ValidationProblemDetails>(StatusCodes.Status400BadRequest)]
    [ProducesResponseType<ProblemDetails>(StatusCodes.Status503ServiceUnavailable)]
    public async Task<ActionResult<CurrentUserResponse>> UpdateProfile(UpdateProfileRequest request, CancellationToken cancellationToken)
    {
        Response.Headers.CacheControl = "no-store";
        if (!int.TryParse(User.FindFirstValue(JwtRegisteredClaimNames.Sub), out var userId) || userId <= 0)
            return Unauthorized();
        try
        {
            var user = await dbContext.Users.SingleOrDefaultAsync(item => item.UserId == userId && item.IsActive, cancellationToken);
            if (user is null) return Unauthorized();
            var streak = await learningActivity.SummaryAsync(userId, learningActivity.Today, cancellationToken);
            user.FullName = request.FullName;
            user.TargetLevel = request.TargetLevel;
            user.AvatarUrl = request.AvatarUrl;
            if (request.PersonalDetails is { } details)
            {
                user.PhoneNumber = details.NormalizedPhone;
                user.DateOfBirth = details.DateOfBirth;
                user.Address = details.Address;
            }
            if (request.LearningPreferences is { } preferences)
            {
                user.LearningPurpose = preferences.LearningPurpose;
                user.PreferredSkill = preferences.PreferredSkill;
                user.DailyGoalMinutes = preferences.DailyGoalMinutes;
            }
            user.UpdatedAt = DateTime.UtcNow;
            await dbContext.SaveChangesAsync(cancellationToken);
            return Ok(CurrentUserResponse.From(user) with { CurrentStreak = streak.CurrentStreak });
        }
        catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested)
        {
            return StatusCode(StatusCodes.Status499ClientClosedRequest);
        }
        catch (DbUpdateConcurrencyException)
        {
            return Problem(statusCode: 409, title: "Tài khoản vừa được cập nhật ở phiên khác. Hãy tải lại hồ sơ.");
        }
        catch (Exception error) when (error is SqlException or DbUpdateException or OperationCanceledException)
        {
            logger.LogError(error, "Database request failed while updating current user profile.");
            return Problem(statusCode: StatusCodes.Status503ServiceUnavailable,
                title: "Chưa thể lưu hồ sơ.", detail: "Vui lòng thử lại sau.");
        }
    }

    [Authorize]
    [HttpGet("me")]
    [ProducesResponseType<CurrentUserResponse>(StatusCodes.Status200OK)]
    [ProducesResponseType(StatusCodes.Status401Unauthorized)]
    [ProducesResponseType<ProblemDetails>(StatusCodes.Status503ServiceUnavailable)]
    public async Task<ActionResult<CurrentUserResponse>> GetCurrentUser(CancellationToken cancellationToken)
    {
        Response.Headers.CacheControl = "no-store";
        if (!int.TryParse(User.FindFirstValue(JwtRegisteredClaimNames.Sub), out var userId) || userId <= 0)
            return Unauthorized();
        try
        {
            var user = await dbContext.Users.AsNoTracking().SingleOrDefaultAsync(item => item.UserId == userId && item.IsActive, cancellationToken);
            if (user is null) return Unauthorized();
            var streak = await learningActivity.SummaryAsync(userId, learningActivity.Today, cancellationToken);
            return Ok(CurrentUserResponse.From(user) with { CurrentStreak = streak.CurrentStreak });
        }
        catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested)
        {
            return StatusCode(StatusCodes.Status499ClientClosedRequest);
        }
        catch (Exception error) when (error is SqlException or OperationCanceledException)
        {
            logger.LogError(error, "Database request failed while loading current user.");
            return Problem(statusCode: StatusCodes.Status503ServiceUnavailable,
                title: "Chưa thể tải tài khoản.", detail: "Hệ thống đang bận. Vui lòng thử lại sau.");
        }
    }
}
