# Windows PowerShell equivalent of bootstrap_android.sh
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
$tmp = Join-Path ([System.IO.Path]::GetTempPath()) ("sta_" + [guid]::NewGuid())
flutter create --org pk.edu --project-name smart_timetable_ai --platforms android "$tmp\scaffold" | Out-Null
$s = "$tmp\scaffold\android"
function CopyIfMissing($src, $dst) { if (-not (Test-Path $dst)) { New-Item -ItemType Directory -Force -Path (Split-Path $dst) | Out-Null; Copy-Item $src $dst -Recurse } }
Get-ChildItem "$s\app\src\main\res" -Recurse -File | ForEach-Object {
  $rel = $_.FullName.Substring("$s\app\src\main\res".Length); CopyIfMissing $_.FullName ("android\app\src\main\res" + $rel) }
CopyIfMissing "$s\gradle\wrapper\gradle-wrapper.jar" "android\gradle\wrapper\gradle-wrapper.jar"
CopyIfMissing "$s\gradlew" "android\gradlew"
CopyIfMissing "$s\gradlew.bat" "android\gradlew.bat"
CopyIfMissing "$s\app\src\debug\AndroidManifest.xml" "android\app\src\debug\AndroidManifest.xml"
CopyIfMissing "$s\app\src\profile\AndroidManifest.xml" "android\app\src\profile\AndroidManifest.xml"
CopyIfMissing "$s\local.properties" "android\local.properties"
Remove-Item $tmp -Recurse -Force
Write-Host "Android scaffolding ready."
