using System.ComponentModel.DataAnnotations;

namespace EnglishLearning.Api.Contracts;

public sealed record GoogleCredentialRequest(
    [Required, StringLength(12288)] string Credential,
    [Required, StringLength(43, MinimumLength = 43)] string Nonce,
    [Required, StringLength(43, MinimumLength = 43)] string Binding,
    [StringLength(128)] string? Password = null,
    [StringLength(97, MinimumLength = 97)] string? PreviousRefreshToken = null,
    bool CreateIfMissing = false,
    [StringLength(150)] string? FullName = null,
    [StringLength(128)] string? ConfirmPassword = null);

public sealed record GoogleUnlinkRequest([Required, StringLength(128)] string Password);
