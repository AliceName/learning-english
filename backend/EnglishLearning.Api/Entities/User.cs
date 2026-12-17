using System.Text.Json.Serialization;
using EnglishLearning.Api.Authentication;

namespace EnglishLearning.Api.Entities;

public sealed class User
{
    public int UserId { get; set; }
    public string Email { get; set; } = string.Empty;
    [JsonIgnore]
    public string? PasswordHash { get; set; }
    [JsonIgnore]
    public string? GoogleSubject { get; set; }
    public string FullName { get; set; } = string.Empty;
    public string Role { get; set; } = UserRoles.User;
    public string? AvatarUrl { get; set; }
    public string? TargetLevel { get; set; }
    [JsonIgnore]
    public string? PhoneNumber { get; set; }
    [JsonIgnore]
    public DateOnly? DateOfBirth { get; set; }
    [JsonIgnore]
    public string? Address { get; set; }
    [JsonIgnore]
    public string? LearningPurpose { get; set; }
    [JsonIgnore]
    public string? PreferredSkill { get; set; }
    [JsonIgnore]
    public int? DailyGoalMinutes { get; set; }
    [JsonIgnore]
    public int AuthVersion { get; set; }
    public int CurrentStreak { get; set; }
    public int LongestStreak { get; set; }
    public DateOnly? LastStudyDate { get; set; }
    public bool IsActive { get; set; } = true;
    public DateTime CreatedAt { get; set; }
    public DateTime UpdatedAt { get; set; }
}
