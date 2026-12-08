-- Apply explicitly to the application database. This change requires dbo.Users.
-- DictationAttempts: one row per checked dictation sentence (server-side progress).
-- DictationAudio: pre-generated audio per sentence and voice, stored through course media storage.
SET XACT_ABORT ON;
BEGIN TRANSACTION;

IF OBJECT_ID(N'dbo.Users', N'U') IS NULL
    THROW 51024, 'Users must exist before applying script 007.', 1;

IF OBJECT_ID(N'dbo.DictationAttempts', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.DictationAttempts (
        AttemptId INT IDENTITY(1,1) NOT NULL,
        UserId INT NOT NULL,
        CefrLevel NVARCHAR(10) NOT NULL,
        SentenceHash BINARY(32) NOT NULL,
        CorrectWords INT NOT NULL,
        TotalWords INT NOT NULL,
        SubmittedAtUtc DATETIME2 NOT NULL,
        CONSTRAINT PK_DictationAttempts PRIMARY KEY (AttemptId),
        CONSTRAINT FK_DictationAttempts_Users FOREIGN KEY (UserId) REFERENCES dbo.Users(UserId),
        CONSTRAINT CK_DictationAttempts_CefrLevel CHECK (CefrLevel COLLATE Latin1_General_100_BIN2 IN (N'A1', N'A2', N'B1', N'B2', N'C1')),
        CONSTRAINT CK_DictationAttempts_Words CHECK (TotalWords BETWEEN 1 AND 100 AND CorrectWords BETWEEN 0 AND TotalWords)
    );
END;

IF OBJECT_ID(N'dbo.DictationAudio', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.DictationAudio (
        SentenceHash BINARY(32) NOT NULL,
        Voice NVARCHAR(10) NOT NULL,
        AudioUrl NVARCHAR(500) NOT NULL,
        CreatedAtUtc DATETIME2 NOT NULL,
        CONSTRAINT PK_DictationAudio PRIMARY KEY (SentenceHash, Voice),
        CONSTRAINT CK_DictationAudio_Voice CHECK (Voice COLLATE Latin1_General_100_BIN2 IN (N'us', N'gb'))
    );
END;

COMMIT TRANSACTION;
