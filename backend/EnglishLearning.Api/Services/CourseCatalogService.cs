using EnglishLearning.Api.Contracts;
using EnglishLearning.Api.Data;
using EnglishLearning.Api.Entities;
using Microsoft.EntityFrameworkCore;

namespace EnglishLearning.Api.Services;

public sealed class CourseCatalogService(EnglishLearningDbContext dbContext)
{
    public async Task<IReadOnlyList<FeaturedCourse>> FeaturedAsync(CancellationToken cancellationToken)
    {
        var courses = await dbContext.Courses.AsNoTracking()
            .Where(course => course.IsPublished && course.SourceType == "system")
            .OrderByDescending(course => course.UpdatedAt)
            .ThenByDescending(course => course.CourseId)
            .Take(3)
            .Select(course => new
            {
                course.CourseId,
                course.Title,
                course.Description,
                Lessons = dbContext.Lessons.Where(lesson => lesson.CourseId == course.CourseId && lesson.IsActive)
                    .Select(lesson => new { lesson.DifficultyLevel, lesson.EstimatedMinutes }).ToList()
            })
            .ToListAsync(cancellationToken);

        return courses.Select(course => new FeaturedCourse(
            course.CourseId, course.Title, course.Description,
            course.Lessons.Count, course.Lessons.Sum(lesson => lesson.EstimatedMinutes ?? 0),
            course.Lessons.Count(lesson => lesson.EstimatedMinutes.HasValue),
            course.Lessons.Select(lesson => lesson.DifficultyLevel).OfType<string>().Distinct().Order().ToArray()
        )).ToArray();
    }

    public async Task<CourseListResponse> ListAsync(int userId, CourseListQuery query, CancellationToken cancellationToken)
    {
        var visible = dbContext.VisibleCourses(userId);
        var enrollments = await ProgressAsync(visible, userId, cancellationToken);
        var summary = new CourseSummary(await visible.CountAsync(cancellationToken),
            enrollments.Values.Count(item => item.Status == "in_progress"),
            enrollments.Values.Count(item => item.Status == "completed"));

        var courses = visible;
        var search = query.Search?.Trim();
        if (!string.IsNullOrEmpty(search))
            courses = courses.Where(course => course.Title.Contains(search) ||
                (course.Description != null && course.Description.Contains(search)));
        if (query.Source is not null)
            courses = courses.Where(course => course.SourceType == query.Source);
        if (query.Level is not null || query.Skill is not null)
            courses = courses.Where(course => dbContext.Lessons.Any(lesson => lesson.CourseId == course.CourseId &&
                lesson.IsActive && (query.Level == null || lesson.DifficultyLevel == query.Level) &&
                (query.Skill == null || lesson.SkillType == query.Skill)));
        if (query.Status != "all")
        {
            var notStarted = query.Status == "not_started";
            var matching = enrollments.Where(item => notStarted || item.Value.Status == query.Status)
                .Select(item => item.Key).ToArray();
            courses = notStarted ? courses.Where(course => !matching.Contains(course.CourseId))
                : courses.Where(course => matching.Contains(course.CourseId));
        }

        var total = await courses.CountAsync(cancellationToken);
        var ranked = courses.Select(course => new
        {
            Course = course,
            EnrollmentCount = dbContext.UserCourses.Count(item => item.CourseId == course.CourseId && item.Status != "abandoned")
        });
        var sorted = query.Sort switch
        {
            "popular" => ranked.OrderByDescending(item => item.EnrollmentCount).ThenByDescending(item => item.Course.UpdatedAt).ThenByDescending(item => item.Course.CourseId),
            "newest" => ranked.OrderByDescending(item => item.Course.CreatedAt).ThenByDescending(item => item.Course.CourseId),
            "title" => ranked.OrderBy(item => item.Course.Title).ThenBy(item => item.Course.CourseId),
            _ => ranked.OrderByDescending(item => item.Course.UpdatedAt).ThenByDescending(item => item.Course.CourseId)
        };
        var page = await sorted.Skip((query.Page - 1) * query.PageSize).Take(query.PageSize).ToListAsync(cancellationToken);
        var ids = page.Select(item => item.Course.CourseId).ToArray();
        var lessons = await dbContext.Lessons.AsNoTracking().Where(item => ids.Contains(item.CourseId) && item.IsActive)
            .Select(item => new { item.CourseId, item.DifficultyLevel, item.SkillType, item.EstimatedMinutes })
            .ToListAsync(cancellationToken);
        var items = page.Select(item =>
        {
            var courseLessons = lessons.Where(lesson => lesson.CourseId == item.Course.CourseId).ToList();
            enrollments.TryGetValue(item.Course.CourseId, out var enrollment);
            return ToListItem(item.Course, courseLessons.Count, courseLessons.Sum(lesson => lesson.EstimatedMinutes ?? 0),
                courseLessons.Count(lesson => lesson.EstimatedMinutes.HasValue),
                courseLessons.Select(lesson => lesson.DifficultyLevel), courseLessons.Select(lesson => lesson.SkillType),
                item.EnrollmentCount, enrollment);
        }).ToList();
        return new CourseListResponse(items, total, query.Page, query.PageSize,
            (int)Math.Ceiling((double)total / query.PageSize), summary);
    }

    public async Task<CourseDetailResponse?> GetAsync(int userId, int courseId, CancellationToken cancellationToken)
    {
        var course = await dbContext.VisibleCourses(userId).SingleOrDefaultAsync(item => item.CourseId == courseId, cancellationToken);
        if (course is null) return null;
        var attemptedIds = AttemptedLessonIds(userId);
        var lessons = await dbContext.Lessons.AsNoTracking().Where(item => item.CourseId == courseId && item.IsActive)
            .OrderBy(item => item.OrderIndex).ThenBy(item => item.LessonId)
            .Select(item => new CourseLessonSummary(item.LessonId, item.Title, item.SkillType, item.DifficultyLevel, item.EstimatedMinutes, item.OrderIndex, null,
                attemptedIds.Contains(item.LessonId)))
            .ToListAsync(cancellationToken);
        var enrollment = await dbContext.UserCourses.AsNoTracking().SingleOrDefaultAsync(item => item.CourseId == courseId && item.UserId == userId, cancellationToken);
        var count = await dbContext.UserCourses.CountAsync(item => item.CourseId == courseId && item.Status != "abandoned", cancellationToken);
        var listeningIds = lessons.Where(item => item.SkillType == "listening").Select(item => item.LessonId).ToArray();
        var attempts = await dbContext.ExerciseResults.AsNoTracking().Where(item => item.UserId == userId && listeningIds.Contains(item.LessonId))
            .GroupBy(item => item.LessonId).Select(group => new
            {
                LessonId = group.Key, Count = group.Count(),
                LatestScore = group.OrderByDescending(item => item.SubmittedAt).ThenByDescending(item => item.ResultId).Select(item => item.Score).First()
            }).ToDictionaryAsync(item => item.LessonId, cancellationToken);
        lessons = lessons.Select(item => attempts.TryGetValue(item.LessonId, out var attempt)
            ? item with { ListeningStatus = new(attempt.Count, attempt.LatestScore) } : item).ToList();
        var listeningProgress = listeningIds.Length == 0 ? null : new ListeningCourseProgress(attempts.Count,
            listeningIds.Length, decimal.Round(100m * attempts.Count / listeningIds.Length, 2));
        return new CourseDetailResponse(ToListItem(course, lessons.Count, lessons.Sum(item => item.EstimatedMinutes ?? 0),
            lessons.Count(item => item.EstimatedMinutes.HasValue), lessons.Select(item => item.DifficultyLevel),
            lessons.Select(item => item.SkillType), count,
            Enrollment(enrollment, lessons.Count(item => item.HasAttempted), lessons.Count)), lessons, listeningProgress);
    }

    // Test membership against active lessons, so retries and scores never change the lesson count.
    private IQueryable<int> AttemptedLessonIds(int userId) =>
        dbContext.ExerciseResults.Where(item => item.UserId == userId).Select(item => item.LessonId)
            .Concat(dbContext.SpeakingAttempts.Where(item => item.UserId == userId).Select(item => item.LessonId))
            .Concat(dbContext.WritingSubmissions.Where(item => item.UserId == userId && item.LessonId != null)
                .Select(item => item.LessonId!.Value));

    private async Task<Dictionary<int, CourseEnrollment>> ProgressAsync(IQueryable<Course> visible, int userId, CancellationToken ct)
    {
        var attemptedIds = AttemptedLessonIds(userId);
        var active = dbContext.Lessons.Where(lesson => lesson.IsActive);
        var completed = active.Where(lesson => attemptedIds.Contains(lesson.LessonId))
            .GroupBy(lesson => lesson.CourseId).Select(group => new { CourseId = group.Key, Done = group.Count() });
        // Speaking attempts can exist before the first UserCourses row. Include those in filters and totals too.
        var rows = await (from course in visible
                          join stored in dbContext.UserCourses.Where(item => item.UserId == userId)
                              on course.CourseId equals stored.CourseId into memberships
                          from stored in memberships.DefaultIfEmpty()
                          join progress in completed on course.CourseId equals progress.CourseId into results
                          from progress in results.DefaultIfEmpty()
                          where stored != null || (int?)progress.Done > 0
                          select new { course.CourseId, Stored = stored, Done = (int?)progress.Done ?? 0,
                              Total = active.Count(lesson => lesson.CourseId == course.CourseId) })
            .AsNoTracking().ToListAsync(ct);
        return rows.ToDictionary(row => row.CourseId, row => Enrollment(row.Stored, row.Done, row.Total)!);
    }

    private static CourseEnrollment? Enrollment(UserCourse? stored, int done, int total)
    {
        if (stored is null && done == 0) return null;
        // Some imported enrollments have a percentage but no per-lesson history.
        if (done == 0 && total > 0 && stored is { ProgressPercent: > 0 })
            return new(stored.Status, stored.ProgressPercent);
        var status = stored?.Status == "abandoned" ? "abandoned" : total > 0 && done == total ? "completed" : "in_progress";
        var percent = total == 0 ? 0 : decimal.Round(100m * done / total, 2, MidpointRounding.AwayFromZero);
        return new(status, percent, done);
    }

    private static CourseListItem ToListItem(Course course, int count, int minutes, int timedCount,
        IEnumerable<string?> levels, IEnumerable<string> skills, int enrollmentCount, CourseEnrollment? enrollment) => new(
        course.CourseId, course.Title, course.Description, course.SourceType, course.CoverImageUrl, course.UpdatedAt,
        count, minutes, timedCount,
        levels.Where(level => level is not null).Select(level => level!).Distinct().Order().ToArray(),
        skills.Distinct().Order().ToArray(), enrollmentCount, enrollment);
}
