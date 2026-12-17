using System.Text.RegularExpressions;

namespace EnglishLearning.Api.Services;

public static class VietnameseLookupCandidates
{
    public static string[] For(string word, string direction)
    {
        if (direction != "vi-en") return [word];
        var canonical = Regex.Replace(word, @"(?<!u)([hklmst])([yỳýỷỹỵ])(?=\s|$)", match =>
            match.Groups[1].Value + "iìíỉĩị"["yỳýỷỹỵ".IndexOf(match.Groups[2].Value[0])]);
        canonical = canonical.Replace("qui", "quy");
        var traditional = ShiftTone(canonical, false);
        var modern = ShiftTone(canonical, true);
        return new[] { word, canonical, traditional, modern }.Distinct(StringComparer.Ordinal).ToArray();
    }

    private static string ShiftTone(string word, bool modern)
    {
        string[] first = ["òa", "óa", "ỏa", "õa", "ọa", "òe", "óe", "ỏe", "õe", "ọe", "ùy", "úy", "ủy", "ũy", "ụy"];
        string[] second = ["oà", "oá", "oả", "oã", "oạ", "oè", "oé", "oẻ", "oẽ", "oẹ", "uỳ", "uý", "uỷ", "uỹ", "uỵ"];
        for (var index = 0; index < first.Length; index++)
            word = word.Replace(modern ? second[index] : first[index], modern ? first[index] : second[index]);
        return word;
    }
}
