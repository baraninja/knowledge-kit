# Remove what install.ps1 added: the skill junctions that point here, and the kp tool. Packages are not touched.
$ErrorActionPreference = "Stop"
$Kit = $PSScriptRoot
$SkillsDir = if ($env:CLAUDE_SKILLS_DIR) { $env:CLAUDE_SKILLS_DIR } else { Join-Path $HOME ".claude\skills" }
foreach ($s in "create-knowledge-package", "create-knowledge-mcp", "create-knowledge-review-web") {
  $link = Join-Path $SkillsDir $s
  $target = Join-Path $Kit "skills\$s"
  $item = Get-Item $link -Force -ErrorAction SilentlyContinue
  if ($item -and $item.LinkType -and ("$($item.Target)" -eq $target -or $item.Target -contains $target)) {
    # Remove the junction only, never the files it points to.
    [System.IO.Directory]::Delete($link)
    Write-Host "tog bort /$s"
  }
}
uv tool uninstall knowledge-kit-engine 2>$null
if ($LASTEXITCODE -eq 0) { Write-Host "tog bort kp" }
