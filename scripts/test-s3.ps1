<#
.SYNOPSIS
Runs the test suite with uploads in S3, using a throwaway SeaweedFS container.

.DESCRIPTION
Starts SeaweedFS on localhost (port 58333 by default), waits until it's ready,
runs `python manage.py test` with the DJANGO_S3_* variables pointing at it, then
removes the container, whether the tests pass or not. Needs Docker, and the
project's virtual environment activated (or python on the PATH).

.EXAMPLE
./scripts/test-s3.ps1
./scripts/test-s3.ps1 -Port 58334 tracker.tests.test_resume_upload_file
#>
param(
    [int]$Port = 58333,
    # Passed on to `manage.py test`, e.g. a test module.
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$TestArgs = @()
)

$ErrorActionPreference = "Stop"
$name = "job-hunter-web-test-s3-$Port"
$settings = @{
    DJANGO_S3_BUCKET            = "job-hunter-web-test"
    DJANGO_S3_ENDPOINT_URL      = "http://127.0.0.1:$Port"
    DJANGO_S3_ACCESS_KEY_ID     = "job_hunter_web_test"
    DJANGO_S3_SECRET_ACCESS_KEY = "job_hunter_web_test_secret"
}

docker run --detach --rm --name $name `
    --env AWS_ACCESS_KEY_ID=$($settings.DJANGO_S3_ACCESS_KEY_ID) `
    --env AWS_SECRET_ACCESS_KEY=$($settings.DJANGO_S3_SECRET_ACCESS_KEY) `
    --env S3_BUCKET=$($settings.DJANGO_S3_BUCKET) `
    --publish "127.0.0.1:${Port}:8333" `
    chrislusf/seaweedfs:4.57 `
    mini -dir=/data -webdav=false -admin.ui=false -vector=false -master.telemetry=false | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Couldn't start the SeaweedFS container." }

$previous = @{}
try {
    Write-Host "Waiting for SeaweedFS on port $Port..."
    $ready = $false
    foreach ($attempt in 1..60) {
        docker exec $name curl -fsS -o /dev/null http://127.0.0.1:8333/healthz 2>$null
        if ($LASTEXITCODE -eq 0) { $ready = $true; break }
        Start-Sleep -Seconds 1
    }
    if (-not $ready) { throw "SeaweedFS didn't become ready within 60 seconds." }

    foreach ($key in $settings.Keys) {
        $previous[$key] = [Environment]::GetEnvironmentVariable($key)
        [Environment]::SetEnvironmentVariable($key, $settings[$key])
    }
    python manage.py test @TestArgs
    $testExitCode = $LASTEXITCODE
}
finally {
    foreach ($key in $previous.Keys) {
        [Environment]::SetEnvironmentVariable($key, $previous[$key])
    }
    docker stop $name | Out-Null
}
exit $testExitCode
