using System.IdentityModel.Tokens.Jwt;
using System.Security.Claims;
using EnglishLearning.Api.Contracts;
using EnglishLearning.Api.Data;
using EnglishLearning.Api.Services;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.AspNetCore.RateLimiting;
using Microsoft.Data.SqlClient;
using Microsoft.EntityFrameworkCore;
using Microsoft.Extensions.Options;
using EnglishLearning.Api.Configuration;

namespace EnglishLearning.Api.Controllers;

[ApiController, Authorize, Route("api/v1/vocabulary"), Tags("Vocabulary")]
[EnableRateLimiting("Vocabulary")]
public sealed class VocabularyController(VocabularyLookupService lookup, IAiVocabularyStore ai, IOptions<DictionarySettings> settings, IOptions<DefinitionAudioSettings> audioOptions, EnglishLearningDbContext db,
    ILogger<VocabularyController> logger) : ControllerBase
{
    [HttpGet]
    [ProducesResponseType<VocabularyResponse>(200)]
    [ProducesResponseType<ProblemDetails>(400)]
    [ProducesResponseType(401)]
    [ProducesResponseType<ProblemDetails>(404)]
    [ProducesResponseType<ProblemDetails>(429)]
    [ProducesResponseType<ProblemDetails>(502)]
    [ProducesResponseType<ProblemDetails>(503)]
    [ProducesResponseType<ProblemDetails>(504)]
    public async Task<ActionResult<VocabularyResponse>> Get([FromQuery] string? word, CancellationToken cancellationToken, [FromQuery] string direction = "en-en")
    {
        Response.Headers.CacheControl = "no-store";
        if (!VocabularyWord.IsDirection(direction)) return Problem(statusCode: 400, title: "Hướng tra chưa hợp lệ.", extensions: new Dictionary<string, object?> { ["code"] = "invalid_direction" });
        if (!VocabularyWord.TryNormalize(word, direction, out var normalized))
        {
            var message = string.IsNullOrWhiteSpace(word) ? "Vui lòng nhập từ hoặc cụm từ cần tra cứu."
                : word.Trim().Length > 100 ? "Từ khóa không được vượt quá 100 ký tự."
                : "Từ khóa chứa ký tự không hợp lệ. Vui lòng kiểm tra lại.";
            return Problem(statusCode: 400, title: message, extensions: new Dictionary<string, object?> { ["code"] = "invalid_word" });
        }
        if (!int.TryParse(User.FindFirstValue(JwtRegisteredClaimNames.Sub), out var userId) || userId <= 0) return Unauthorized();
        try
        {
            if (!await db.Users.AnyAsync(user => user.UserId == userId && user.IsActive, cancellationToken)) return Unauthorized();
            var result = await lookup.LookupAsync(normalized, direction, userId, cancellationToken);
            return Ok(VocabularyPresentation.Apply(result, audioOptions.Value) with {
                AudioTimeoutSeconds = settings.Value.AudioTimeoutSeconds,
                EnableTextToSpeechFallback = settings.Value.EnableTextToSpeechFallback
            });
        }
        catch (VocabularyException error)
        {
            logger.LogWarning("Vocabulary lookup returned {Code} ({StatusCode}).", error.Code, error.StatusCode);
            if (error.RetryAfterSeconds is int seconds) Response.Headers.RetryAfter = seconds.ToString(System.Globalization.CultureInfo.InvariantCulture);
            return Problem(statusCode: error.StatusCode, title: error.Message, extensions: new Dictionary<string, object?> { ["code"] = error.Code });
        }
        catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested) { return StatusCode(499); }
        catch (Exception error) when (error is SqlException or OperationCanceledException)
        {
            logger.LogWarning("Vocabulary account authorization failed ({ErrorType}).", error.GetType().Name);
            return Problem(statusCode: 503, title: "Chưa kiểm tra được phiên đăng nhập. Vui lòng thử lại.");
        }
    }
    [HttpPost("report"), RequestSizeLimit(2048)]
    public async Task<IActionResult> Report(ReportRequest request, CancellationToken token)
    {
        if (!VocabularyWord.TryNormalize(request.Word, request.Direction, out var word)) return BadRequest();
        if (!int.TryParse(User.FindFirstValue(JwtRegisteredClaimNames.Sub), out var id) || id <= 0 ||
            !await db.Users.AnyAsync(u => u.UserId == id && u.IsActive, token)) return Unauthorized();
        if (!settings.Value.EnableAiPersistence) return NotFound();
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(token);
        timeout.CancelAfter(TimeSpan.FromSeconds(settings.Value.MongoTimeoutSeconds));
        try { return await ai.ReportAsync($"{request.Direction}:{word}", timeout.Token) ? NoContent() : NotFound(); }
        catch (Exception e) when (AiVocabularyQueue.StorageError(e)) { return StatusCode(503); }
    }

    public sealed record ReportRequest(string Word, string Direction);
}
