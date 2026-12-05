using System.IdentityModel.Tokens.Jwt;
using System.Security.Claims;
using EnglishLearning.Api.Data;
using EnglishLearning.Api.Services;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Data.SqlClient;
using Microsoft.EntityFrameworkCore;

namespace EnglishLearning.Api.Controllers;

[ApiController, Authorize, Route("api/v1/grammar-library"), Tags("Grammar practice"), Produces("application/json")]
public sealed class GrammarLibraryController(GrammarLibraryService library, EnglishLearningDbContext db,
    ILogger<GrammarLibraryController> logger) : ControllerBase
{
    [HttpGet]
    public async Task<ActionResult<GrammarLibraryResponse>> Get(CancellationToken ct)
    {
        Response.Headers.CacheControl = "private, no-store";
        if (!int.TryParse(User.FindFirstValue(JwtRegisteredClaimNames.Sub), out var userId) || userId <= 0) return Unauthorized();
        try
        {
            if (!await db.Users.AnyAsync(item => item.UserId == userId && item.IsActive, ct)) return Unauthorized();
            return Ok(await library.GetAsync(userId, ct));
        }
        catch (OperationCanceledException) when (ct.IsCancellationRequested) { return StatusCode(499); }
        catch (Exception error) when (error is SqlException or DbUpdateException or OperationCanceledException)
        {
            logger.LogError(error, "Grammar library request failed.");
            return Problem(statusCode: 503, title: "Chưa thể mở thư viện ngữ pháp. Vui lòng thử lại.");
        }
    }
}
