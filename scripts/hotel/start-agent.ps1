param(
    [string]$ServerUrl = "http://127.0.0.1:8088",
    [string]$Token = $env:INFRAPULSE_AGENT_TOKEN,
    [string]$RepoDir = "C:\AI\InfraPulse-v190"
)

$ErrorActionPreference = "Stop"

if (-not $Token) {
    throw "Set INFRAPULSE_AGENT_TOKEN or pass -Token"
}

$python = Join-Path $RepoDir ".venv\Scripts\python.exe"
$agentScript = Join-Path $RepoDir "agent\windows_agent.py"

& $python $agentScript --server $ServerUrl --token $Token
