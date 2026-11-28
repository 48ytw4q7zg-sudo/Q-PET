[CmdletBinding()]
param([string]$Wave,[switch]$List)
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
try {
    Add-Type -AssemblyName System.Speech
    $recognizers=@([System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers())
    if($List){[pscustomobject]@{cultures=@($recognizers|ForEach-Object {$_.Culture.Name})}|ConvertTo-Json -Compress;exit 0}
    $selected=$recognizers|Where-Object {$_.Culture.TwoLetterISOLanguageName -eq 'zh'}|Select-Object -First 1
    if(!$selected){$selected=$recognizers|Select-Object -First 1}
    if(!$selected){throw 'recognizer-unavailable'}
    $engine=New-Object System.Speech.Recognition.SpeechRecognitionEngine($selected)
    try{
        $dictation=New-Object System.Speech.Recognition.DictationGrammar
        $dictation.Weight=0.65
        $engine.LoadGrammar($dictation)
        $card=Join-Path $PSScriptRoot '..\persona\q-pet.json'
        if($selected.Culture.TwoLetterISOLanguageName -eq 'zh' -and (Test-Path -LiteralPath $card)){
            $terms=([IO.File]::ReadAllText($card,[Text.Encoding]::UTF8)|ConvertFrom-Json).speechPhrases
            $choices=[System.Speech.Recognition.Choices]::new([string[]]$terms)
            $builder=[System.Speech.Recognition.GrammarBuilder]::new();$builder.Culture=$selected.Culture;$builder.Append($choices)
            $phrases=[System.Speech.Recognition.Grammar]::new($builder);$phrases.Weight=1.0;$engine.LoadGrammar($phrases)
        }
        if($Wave){$engine.SetInputToWaveFile([IO.Path]::GetFullPath($Wave))}else{$engine.SetInputToDefaultAudioDevice()}
        $answer=$engine.Recognize([TimeSpan]::FromSeconds(6))
        $words=if($answer){$answer.Text}else{''}
        [pscustomobject]@{text=$words;culture=$selected.Culture.Name}|ConvertTo-Json -Compress
    }finally{$engine.Dispose()}
}catch{[pscustomobject]@{error='recognizer-or-microphone-unavailable'}|ConvertTo-Json -Compress;exit 1}
