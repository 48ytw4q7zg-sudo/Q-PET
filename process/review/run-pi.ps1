param(
    [Parameter(Mandatory)] [string]$PromptFile,
    [Parameter(Mandatory)] [string]$EvidenceFile,
    [string]$AllowedTools = 'read,grep,find,ls'
)
$ErrorActionPreference = 'Continue'
$prompt = [IO.File]::ReadAllText((Resolve-Path -LiteralPath $PromptFile)).Trim()
if (!$prompt.StartsWith('LANE_SUBTASK') -or $prompt.Contains([char]10)) { throw 'One scoped positional prompt is required.' }
$events = [Collections.Generic.List[object]]::new()
$start = [DateTimeOffset]::Now
$pic = (Get-Command pic.ps1).Source
& $pic --no-update --no-session --mode json --tools $AllowedTools --thinking max -p $prompt 2>&1 | ForEach-Object {
    $line = $_.ToString()
    try { $entry = $line | ConvertFrom-Json -ErrorAction Stop } catch { $entry = $null }
    if ($null -ne $entry) {
        switch ($entry.type) {
            'tool_execution_start' {
                $events.Add([ordered]@{type=$entry.type;tool=$entry.toolName;path=$entry.args.path;offset=$entry.args.offset;limit=$entry.args.limit})
            }
            'tool_execution_end' {
                $length = @( $entry.result.content | Where-Object type -eq 'text' | ForEach-Object { $_.text.Length } ) | Measure-Object -Sum
                $events.Add([ordered]@{type=$entry.type;tool=$entry.toolName;isError=$entry.isError;textLength=$length.Sum})
            }
            'message_end' {
                $msg = $entry.message
                if ($msg.role -eq 'assistant') {
                    $text = ($msg.content | Where-Object type -eq 'text' | ForEach-Object text) -join ' '
                    $errorText = [string]$msg.errorMessage
                    $errorText = $errorText -replace '(?i)(bearer\s+|sk-|github_pat_|ghp_)[0-9a-z._-]+','[redacted]'
                    if ($errorText.Length -gt 450) { $errorText = $errorText.Substring(0,450) }
                    $events.Add([ordered]@{type=$entry.type;model=$msg.model;provider=$msg.provider;reason=$msg.stopReason;error=$errorText;text=$text;input=$msg.usage.input;output=$msg.usage.output})
                }
            }
        }
    } elseif ($line -match '^(Error|Warning: No models match|pi installation is incomplete|pic check: FAILED)') {
        $events.Add([ordered]@{type='diagnostic';summary=$line.Substring(0,[Math]::Min(220,$line.Length))})
    }
}
$code = $LASTEXITCODE
$record = [ordered]@{started=$start.ToString('o');elapsedSeconds=([DateTimeOffset]::Now-$start).TotalSeconds;exitCode=$code;events=$events}
$json = $record | ConvertTo-Json -Depth 7
[IO.File]::WriteAllText($EvidenceFile,$json,[Text.UTF8Encoding]::new($false))
$json
exit $code
