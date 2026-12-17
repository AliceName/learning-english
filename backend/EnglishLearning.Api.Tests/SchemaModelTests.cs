using System.Text.RegularExpressions;
using System.Globalization;
using EnglishLearning.Api.Data;
using Microsoft.EntityFrameworkCore;
using Microsoft.EntityFrameworkCore.Infrastructure;
using Microsoft.EntityFrameworkCore.Metadata;

namespace EnglishLearning.Api.Tests;

public sealed class SchemaModelTests
{
    [Fact]
    public void Every_table_column_and_constraint_matches_the_approved_markdown()
    {
        using var context = new EnglishLearningDbContext(
            new DbContextOptionsBuilder<EnglishLearningDbContext>()
                .UseSqlServer("Server=localhost;Database=ModelValidation;Integrated Security=True").Options);
        var schema = ApprovedSchema.Read();
        var entities = context.Model.GetEntityTypes().ToDictionary(entity => entity.GetTableName()!);
        Assert.Equal(19, schema.Count);
        Assert.Equal(162, schema.Values.Sum(columns => columns.Count));
        Assert.Equal(schema.Keys.Order(), entities.Keys.Order());

        foreach (var (table, columns) in schema)
        {
            var entity = entities[table];
            Assert.Equal("dbo", entity.GetSchema());
            Assert.Equal(columns.Select(column => column.Name).Order(), entity.GetProperties().Select(property => property.Name).Order());
            string[] expectedIndexes = table switch
            {
                "Users" => ["UX_Users_GoogleSubject"],
                "TranslationPrompts" => ["UX_TranslationPrompts_ActiveHash", "UX_TranslationPrompts_ActiveRotation"],
                "TranslationAcceptedAnswers" => ["UX_TranslationAcceptedAnswers_Original", "UX_TranslationAcceptedAnswers_PromptHash"],
                _ => []
            };
            Assert.Equal(expectedIndexes, entity.GetIndexes().Select(index => index.GetDatabaseName()).Order());
            Assert.All(entity.GetIndexes(), index => Assert.True(index.IsUnique));
            foreach (var column in columns)
            {
                var property = entity.FindProperty(column.Name)!;
                Assert.Equal(column.Type.ToLowerInvariant(), property.GetColumnType());
                Assert.Equal(column.Nullable, property.IsNullable);
                Assert.Equal(column.Identity, property.GetValueGenerationStrategy() == SqlServerValueGenerationStrategy.IdentityColumn);
                Assert.Equal(column.Rules.Contains("PK"), property.IsPrimaryKey());
                Assert.False(property.IsShadowProperty());
                var literalDefault = property.FindAnnotation(RelationalAnnotationNames.DefaultValue)?.Value;
                var actualDefault = property.GetDefaultValueSql() ?? (literalDefault is null
                    ? null : Convert.ToString(literalDefault, CultureInfo.InvariantCulture));
                Assert.Equal(ApprovedSchema.NormalizeDefault(column.Default, column.Type), ApprovedSchema.NormalizeDefault(actualDefault, column.Type));
            }
        }

        Assert.Equal(25, entities.Values.Sum(entity => entity.GetForeignKeys().Count()));
        Assert.Equal(2, entities.Values.Sum(entity => entity.GetForeignKeys().Count(foreignKey => foreignKey.DeleteBehavior == DeleteBehavior.Cascade)));
        Assert.All(entities.Values.SelectMany(entity => entity.GetForeignKeys()), foreignKey =>
            Assert.Contains(foreignKey.DeleteBehavior, new[] { DeleteBehavior.NoAction, DeleteBehavior.Cascade }));
        var design = context.GetService<IDesignTimeModel>().Model.GetEntityTypes().ToList();
        Assert.Equal(24, design.Sum(entity => entity.GetCheckConstraints().Count()));
        var users = design.Single(entity => entity.GetTableName() == "Users");
        Assert.Equal("Latin1_General_100_BIN2", users.FindProperty("GoogleSubject")!.GetCollation());
        Assert.Equal("[GoogleSubject] IS NOT NULL", users.GetIndexes().Single().GetFilter());
        Assert.Equal("NULLIF([PasswordHash], N'') IS NOT NULL OR NULLIF([GoogleSubject], N'') IS NOT NULL",
            users.GetCheckConstraints().Single(c => c.Name == "CK_Users_LoginMethod").Sql);
        Assert.Equal(4, entities.Values.Sum(entity => entity.GetKeys().Count(key => !key.IsPrimaryKey())));
    }
}

internal sealed record ApprovedColumn(string Name, string Type, string Rules)
{
    public bool Nullable => Rules.StartsWith("NULL", StringComparison.Ordinal);
    public bool Identity => Rules.Contains("IDENTITY");
    public string? Default => Regex.Match(Rules, @"DEFAULT (SYSDATETIME\(\)|'[^']*'|[0-9]+(?:\.[0-9]+)?)") is { Success: true } match ? match.Groups[1].Value : null;
}

internal static class ApprovedSchema
{
    public static Dictionary<string, List<ApprovedColumn>> Read()
    {
        var source = File.ReadAllText(Path.Combine(AppContext.BaseDirectory, "DATABASE_SCHEMA.md"));
        var result = new Dictionary<string, List<ApprovedColumn>>();
        foreach (var section in Regex.Split(source, @"(?m)^### 2\.\d+\. ").Skip(1))
        {
            var table = Regex.Match(section, @"^\w+").Value;
            var columns = Regex.Matches(section, @"(?m)^\| (\w+) \| ([A-Z][A-Z0-9]*(?:\([^)]*\))?) \| (.*?) \|")
                .Select(match => new ApprovedColumn(match.Groups[1].Value, match.Groups[2].Value, match.Groups[3].Value)).ToList();
            result.Add(table, columns);
        }
        return result;
    }

    public static string? NormalizeDefault(string? value, string columnType)
    {
        var normalized = value?.Replace("(", "").Replace(")", "").Replace("N'", "'").Replace("'", "")
            .Replace("True", "1").Replace("False", "0").ToLowerInvariant();
        // EF emits CONVERT([bit], (0|1)) for literal SQL Server bit defaults.
        if (columnType == "BIT" && (normalized is "convert[bit],0" or "convert[bit],1")) return normalized[^1..];
        if (columnType.StartsWith("DECIMAL(", StringComparison.Ordinal) &&
            decimal.TryParse(normalized, NumberStyles.AllowLeadingSign | NumberStyles.AllowDecimalPoint, CultureInfo.InvariantCulture, out var number))
            return number.ToString("G29", CultureInfo.InvariantCulture);
        return normalized;
    }
}
