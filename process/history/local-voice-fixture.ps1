param([string]$Output)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Speech
$tts=New-Object System.Speech.Synthesis.SpeechSynthesizer
try{$v=$tts.GetInstalledVoices()|Where-Object {$_.VoiceInfo.Culture.Name -eq 'zh-CN'}|Select-Object -First 1; if($v){$tts.SelectVoice($v.VoiceInfo.Name)}; $tts.SetOutputToWaveFile($Output);$tts.Speak(([string][char]0x4f60)+[char]0x597d+[char]0x5c0f+[char]0x9cb8+[char]0x9c7c)}finally{$tts.Dispose()}