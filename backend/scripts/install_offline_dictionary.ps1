param([string]$SourceFile)
$ErrorActionPreference = 'Stop'
$qaExpectedHash = '9259403F0675B2991A1BD0EF6D0DBC5933AFDB135632AF095A60662F09BBF1D3'
$qaDestinationDir = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\EnglishLearning.Api\App_Data\dictionary'))
$qaDestination = Join-Path $qaDestinationDir 'dictionary.db'
if (Test-Path -LiteralPath $qaDestination) {
    if ((Get-FileHash -LiteralPath $qaDestination -Algorithm SHA256).Hash -ne $qaExpectedHash) {
        throw "A different dictionary exists at $qaDestination. Use MinhqndDictionarySettings__OfflineDatabasePath to select another file."
    }
    Write-Output "The verified dictionary is already installed at $qaDestination."
    return
}
New-Item -Path $qaDestinationDir -ItemType Directory -Force | Out-Null
$qaTemporary = Join-Path $qaDestinationDir ('dictionary-' + [Guid]::NewGuid().ToString('N') + '.download')
try {
    if ($SourceFile) {
        Copy-Item -LiteralPath $SourceFile -Destination $qaTemporary
    } else {
        $qaUri = 'https://github.com/minhqnd/dictionary/releases/download/v2.0.0/dictionary.db'
        Invoke-WebRequest -Uri $qaUri -OutFile $qaTemporary -TimeoutSec 300 -MaximumRedirection 4
    }
    if ((Get-FileHash -LiteralPath $qaTemporary -Algorithm SHA256).Hash -ne $qaExpectedHash) {
        throw 'The database file does not match the published SHA-256 for v2.0.0.'
    }
    [IO.File]::Move($qaTemporary, $qaDestination)
    Write-Output "Installed the verified Minhqnd v2.0.0 dictionary at $qaDestination."
} finally {
    if (Test-Path -LiteralPath $qaTemporary -PathType Leaf) { Remove-Item -LiteralPath $qaTemporary }
}
