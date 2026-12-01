using EnglishLearning.Api.Services;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace EnglishLearning.Api.Controllers;

/// <summary>Open practice content (no learner data): random sentences for dictation by CEFR level.</summary>
[ApiController]
[Route("api/v1/dictation")]
[Tags("Dictation")]
public sealed class DictationController(DictationLibrary library) : ControllerBase
{
    [AllowAnonymous, HttpGet("sentences")]
    public IActionResult Sentences([FromQuery] string level = "A2", [FromQuery] int count = 10)
    {
        Response.Headers.CacheControl = "no-store";
        if (!DictationLibrary.Levels.Contains(level)) return BadRequest(new { detail = "Cấp độ phải là A1, A2, B1, B2 hoặc C1." });
        try { return Ok(library.Pick(level, count)); }
        catch (Exception e) when (e is IOException or System.Text.Json.JsonException or InvalidOperationException or KeyNotFoundException)
        { return Problem(statusCode: 503, title: "Chưa tải được kho câu chép chính tả."); }
    }

    [AllowAnonymous, HttpGet("levels")]
    public IActionResult Levels()
    {
        try { return Ok(library.Counts()); }
        catch (Exception e) when (e is IOException or System.Text.Json.JsonException or InvalidOperationException or KeyNotFoundException)
        { return Problem(statusCode: 503, title: "Chưa tải được kho câu chép chính tả."); }
    }
}
