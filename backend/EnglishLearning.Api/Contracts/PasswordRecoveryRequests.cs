using System.ComponentModel.DataAnnotations;

namespace EnglishLearning.Api.Contracts;

public sealed class ForgotPasswordRequest
{
    private readonly string email = "";

    [Required, EmailAddress, StringLength(255)]
    public string Email
    {
        get => email;
        init => email = value?.Trim().ToLowerInvariant() ?? "";
    }
}

public sealed class ResetPasswordRequest
{
    [Required, StringLength(2048)]
    public string Token { get; init; } = "";

    [Required, StringLength(128, MinimumLength = 8)]
    public string NewPassword { get; init; } = "";

    [Required, StringLength(128), Compare(nameof(NewPassword))]
    public string ConfirmPassword { get; init; } = "";
}
