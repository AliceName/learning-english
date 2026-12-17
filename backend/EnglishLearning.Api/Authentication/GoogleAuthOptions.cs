using System.Text.RegularExpressions;

namespace EnglishLearning.Api.Authentication;

public sealed class GoogleAuthOptions
{
    public string Mode { get; set; } = "Off";
    public string ClientId { get; set; } = "";
    public string[] AllowedUserIds { get; set; } = [];

    public bool CanRegister => Mode == "Full" && AllowedUserIds.Length == 0;
    public bool CanLink => Mode is "Link" or "Full";
    public bool Enabled => (CanLink || Mode == "LinkedOnly") && ClientId.Length is > 0 and <= 255 &&
        Regex.IsMatch(ClientId, @"\A[0-9]+-[a-zA-Z0-9_-]+\.apps\.googleusercontent\.com\z");

    public bool Allows(int userId) => AllowedUserIds.Length == 0 ||
        AllowedUserIds.Contains(userId.ToString(System.Globalization.CultureInfo.InvariantCulture));
}
