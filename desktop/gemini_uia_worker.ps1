# Persistent Windows UI Automation worker for NexusDesk -> Gemini.exe Silent Helper.
# Communicates via UTF-8 JSON lines over stdin/stdout (~30-60ms per query, zero external deps).

[Console]::InputEncoding = [System.Text.Encoding]::UTF8
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$ErrorActionPreference = "SilentlyContinue"

Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes

$UIA = [System.Windows.Automation.AutomationElement]
$ScopeDesc = [System.Windows.Automation.TreeScope]::Descendants
$CondTrue = [System.Windows.Automation.Condition]::TrueCondition
$CondDoc = New-Object System.Windows.Automation.PropertyCondition($UIA::ControlTypeProperty, [System.Windows.Automation.ControlType]::Document)
$CondBtn = New-Object System.Windows.Automation.PropertyCondition($UIA::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)
$CondEdit = New-Object System.Windows.Automation.PropertyCondition($UIA::ControlTypeProperty, [System.Windows.Automation.ControlType]::Edit)
$CondText = New-Object System.Windows.Automation.PropertyCondition($UIA::ControlTypeProperty, [System.Windows.Automation.ControlType]::Text)

function Get-RectObj($el) {
  try {
    $r = $el.Current.BoundingRectangle
    if ([double]::IsInfinity($r.Left) -or [double]::IsNaN($r.Left) -or $r.Width -le 0 -or $r.Height -le 0) {
      return $null
    }
    return @{
      x = [int][Math]::Round($r.Left)
      y = [int][Math]::Round($r.Top)
      w = [int][Math]::Round($r.Width)
      h = [int][Math]::Round($r.Height)
    }
  } catch {
    return $null
  }
}

function Get-Root($hwndLong) {
  if ($hwndLong -le 0) { return $null }
  try {
    $root = $UIA::FromHandle([IntPtr]$hwndLong)
    if ($null -ne $root) {
      # Touch Document once so Chromium keeps its lazy accessibility tree awake
      $null = $root.FindFirst($ScopeDesc, $CondDoc)
    }
    return $root
  } catch {
    return $null
  }
}

function Is-StopButtonName([string]$name) {
  if ([string]::IsNullOrWhiteSpace($name)) { return $false }
  $n = $name.Trim()
  if ($n -match "\u5171\u4eab|share|sharing|\u5c4f\u5e55|screen|\u5f55\u5c4f|\u8bed\u97f3|voice|mic") { return $false }
  if ($n -match "^(\u505c\u6b62|\u505c\u6b62\u56de\u7b54|\u505c\u6b62\u751f\u6210|\u505c\u6b62\u54cd\u5e94|\u505c\u6b62\u56de\u590d|Stop|Stop response|Stop generating|Stop answering|Cancel response)$") { return $true }
  if ($n -match "\u505c\u6b62\u56de\u7b54|\u505c\u6b62\u751f\u6210|\u505c\u6b62\u54cd\u5e94|Stop response|Stop generating") { return $true }
  return $false
}

function Is-FeedbackButtonName([string]$name) {
  if ([string]::IsNullOrWhiteSpace($name)) { return $false }
  $n = $name.Trim()
  if ($n -match "^(\u597d\u8bc4|\u56de\u590d\u4e0d\u9519|\u56de\u7b54\u4e0d\u9519|\u8d5e|\u559c\u6b22|\u6709\u5e2e\u52a9|Good response|Thumb up|Thumbs up|Like response)$") { return $true }
  if ($n -match "\u597d\u8bc4|\u56de\u590d\u4e0d\u9519|Good response|Thumb up|Thumbs up") { return $true }
  return $false
}

function Is-ResponseCopyButtonName([string]$name) {
  if ([string]::IsNullOrWhiteSpace($name)) { return $false }
  $n = $name.Trim()
  # Explicitly EXCLUDE mid-stream code-block copy buttons & share links!
  if ($n -match "\u4ee3\u7801|code|\u94fe\u63a5|link|\u63d0\u793a|prompt") { return $false }
  if ($n -match "^(\u590d\u5236|\u590d\u5236\u56de\u7b54|\u590d\u5236\u56de\u590d|\u590d\u5236\u5185\u5bb9|Copy|Copy response|Copy answer|Copy text)$") { return $true }
  if ($n -match "\u590d\u5236\u56de\u7b54|\u590d\u5236\u56de\u590d|Copy response|Copy answer") { return $true }
  return $false
}

function Is-ActiveThinkingText([string]$name) {
  if ([string]::IsNullOrWhiteSpace($name)) { return $false }
  $n = $name.Trim()
  # Finished thinking toggle buttons say "\u663e\u793a\u601d\u8003\u8fc7\u7a0b / Show thinking" -> NOT actively thinking!
  if ($n -match "\u663e\u793a\u601d\u8003|\u9690\u85cf\u601d\u8003|\u67e5\u770b\u601d\u8003|Show thinking|Hide thinking|View thinking|Thought for") { return $false }
  if ($n -match "^(\u6b63\u5728\u601d\u8003|\u601d\u8003\u4e2d|\u6b63\u5728\u751f\u6210|\u6b63\u5728\u56de\u7b54|\u6b63\u5728\u641c\u7d22|\u6b63\u5728\u7814\u7a76|\u6b63\u5728\u5206\u6790|Thinking|Generating|Searching|Researching|Just a sec)") { return $true }
  return $false
}

function Handle-Snapshot($hwndLong) {
  $root = Get-Root $hwndLong
  if ($null -eq $root) { return @{ ok = $false; error = "root_not_found" } }

  $btns = $root.FindAll($ScopeDesc, $CondBtn)
  $edits = $root.FindAll($ScopeDesc, $CondEdit)

  $hasStop = $false
  $hasThinking = $false
  $feedbackCount = 0
  $copyCount = 0
  $sendPresent = $false
  $chats = New-Object System.Collections.Generic.List[string]
  $stopNames = New-Object System.Collections.Generic.List[string]

  for ($i = 0; $i -lt $btns.Count; $i++) {
    $el = $btns.Item($i)
    $name = ""
    try { $name = [string]$el.Current.Name } catch { continue }
    if ([string]::IsNullOrWhiteSpace($name)) { continue }

    if ($name -match "^\u201c(.+)\u201d\u7684\u66f4\u591a\u9009\u9879$") {
      if ($chats.Count -lt 25) { $chats.Add($Matches[1]) }
      continue
    }

    $offscreen = $false
    try { $offscreen = [bool]$el.Current.IsOffscreen } catch {}

    if ((Is-StopButtonName $name) -and (-not $offscreen)) {
      $hasStop = $true
      $stopNames.Add($name)
    }
    if (Is-FeedbackButtonName $name) {
      $feedbackCount++
    }
    if (Is-ResponseCopyButtonName $name) {
      $copyCount++
    }
    if ($name -match "^(\u53d1\u9001|\u63d0\u4ea4|\u53d1\u9001\u6d88\u606f|Send|Submit|Send message)$") {
      $sendPresent = $true
    }
    if ((Is-ActiveThinkingText $name) -and (-not $offscreen)) {
      $hasThinking = $true
    }
  }

  # Also scan Text elements inside Document for active thinking/searching indicators
  if (-not $hasThinking) {
    $texts = $root.FindAll($ScopeDesc, $CondText)
    $limit = [Math]::Min($texts.Count, 300)
    for ($i = [Math]::Max(0, $texts.Count - $limit); $i -lt $texts.Count; $i++) {
      $t = ""
      try { $t = [string]$texts.Item($i).Current.Name } catch { continue }
      if ($t.Length -gt 0 -and $t.Length -le 48 -and (Is-ActiveThinkingText $t)) {
        $hasThinking = $true
        break
      }
    }
  }

  $hasPrompt = $false
  for ($i = 0; $i -lt $edits.Count; $i++) {
    $en = ""
    try { $en = [string]$edits.Item($i).Current.Name } catch {}
    if ($en -match "\u8f93\u5165\u63d0\u793a|Gemini|prompt|Ask") {
      $hasPrompt = $true
      break
    }
  }
  if (-not $hasPrompt -and $edits.Count -gt 0) { $hasPrompt = $true }

  return @{
    ok = $true
    has_prompt_edit = $hasPrompt
    has_stop_button = $hasStop
    stop_buttons = @($stopNames)
    has_thinking_indicator = $hasThinking
    feedback_count = $feedbackCount
    copy_response_count = $copyCount
    send_present = $sendPresent
    total_buttons = $btns.Count
    chats = @($chats)
  }
}

function Handle-FocusPrompt($hwndLong) {
  $root = Get-Root $hwndLong
  if ($null -eq $root) { return @{ ok = $false; error = "root_not_found" } }
  $edits = $root.FindAll($ScopeDesc, $CondEdit)
  $target = $null
  for ($i = 0; $i -lt $edits.Count; $i++) {
    $el = $edits.Item($i)
    $en = ""
    try { $en = [string]$el.Current.Name } catch {}
    if ($en -match "\u8f93\u5165\u63d0\u793a|Gemini|prompt|Ask") {
      $target = $el
      break
    }
  }
  if ($null -eq $target -and $edits.Count -gt 0) {
    $target = $edits.Item($edits.Count - 1)
  }
  if ($null -eq $target) {
    return @{ ok = $false; error = "prompt_edit_not_found" }
  }
  $focused = $false
  try {
    $target.SetFocus()
    $focused = $true
  } catch {}
  return @{
    ok = $true
    focused = $focused
    name = [string]$target.Current.Name
    rect = (Get-RectObj $target)
  }
}

function Handle-InvokeSend($hwndLong) {
  $root = Get-Root $hwndLong
  if ($null -eq $root) { return @{ ok = $false; error = "root_not_found" } }
  $btns = $root.FindAll($ScopeDesc, $CondBtn)
  for ($i = $btns.Count - 1; $i -ge 0; $i--) {
    $el = $btns.Item($i)
    $n = ""
    try { $n = [string]$el.Current.Name } catch { continue }
    if ($n -match "^(\u53d1\u9001|\u63d0\u4ea4|\u53d1\u9001\u6d88\u606f|Send|Submit|Send message)$") {
      try {
        $pat = $el.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern)
        if ($null -ne $pat) {
          $pat.Invoke()
          return @{ ok = $true; name = $n }
        }
      } catch {}
      return @{ ok = $false; name = $n; rect = (Get-RectObj $el) }
    }
  }
  return @{ ok = $false; error = "send_button_not_found" }
}

function Handle-NewChat($hwndLong) {
  $root = Get-Root $hwndLong
  if ($null -eq $root) { return @{ ok = $false; error = "root_not_found" } }
  $btns = $root.FindAll($ScopeDesc, $CondBtn)
  for ($i = 0; $i -lt $btns.Count; $i++) {
    $el = $btns.Item($i)
    $n = ""
    try { $n = [string]$el.Current.Name } catch { continue }
    if ($n -match "^(\u53d1\u8d77\u65b0\u5bf9\u8bdd|\u65b0\u5bf9\u8bdd|\u65b0\u5efa\u5bf9\u8bdd|New chat|Start new chat)$") {
      try {
        $pat = $el.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern)
        if ($null -ne $pat) {
          $pat.Invoke()
          return @{ ok = $true; name = $n }
        }
      } catch {}
      return @{ ok = $false; name = $n; rect = (Get-RectObj $el) }
    }
  }
  return @{ ok = $false; error = "new_chat_button_not_found" }
}

function Handle-InvokeLastCopy($hwndLong) {
  $root = Get-Root $hwndLong
  if ($null -eq $root) { return @{ ok = $false; error = "root_not_found" } }
  $btns = $root.FindAll($ScopeDesc, $CondBtn)
  $target = $null
  $targetName = ""
  for ($i = $btns.Count - 1; $i -ge 0; $i--) {
    $el = $btns.Item($i)
    $n = ""
    try { $n = [string]$el.Current.Name } catch { continue }
    if (Is-ResponseCopyButtonName $n) {
      $target = $el
      $targetName = $n
      break
    }
  }
  if ($null -eq $target) {
    return @{ ok = $false; error = "copy_button_not_found" }
  }
  $invoked = $false
  try {
    $pat = $target.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern)
    if ($null -ne $pat) {
      $pat.Invoke()
      $invoked = $true
    }
  } catch {}
  return @{
    ok = $invoked
    name = $targetName
    rect = (Get-RectObj $target)
  }
}

function Handle-ExtractLastText($hwndLong) {
  $root = Get-Root $hwndLong
  if ($null -eq $root) { return @{ ok = $false; error = "root_not_found" } }
  $texts = $root.FindAll($ScopeDesc, $CondText)
  $parts = New-Object System.Collections.Generic.List[string]
  for ($i = 0; $i -lt $texts.Count; $i++) {
    $el = $texts.Item($i)
    $n = ""
    try { $n = [string]$el.Current.Name } catch { continue }
    if ([string]::IsNullOrWhiteSpace($n)) { continue }
    $r = Get-RectObj $el
    # Skip left sidebar items if they are narrow on the far left
    if ($null -ne $r -and $r.x -lt 260 -and $r.w -lt 260) { continue }
    $parts.Add($n.Trim())
  }
  # Return tail block (excluding trailing prompt/footer hints)
  $joined = ($parts -join "`n")
  if ($joined.Length -gt 12000) {
    $joined = $joined.Substring($joined.Length - 12000)
  }
  return @{ ok = $true; text = $joined }
}

while ($true) {
  $line = [Console]::In.ReadLine()
  if ($null -eq $line) { break }
  $line = $line.Trim()
  if ($line.Length -eq 0) { continue }

  try {
    $req = $line | ConvertFrom-Json
    $cmd = [string]$req.cmd
    $hwnd = 0L
    if ($null -ne $req.hwnd) { $hwnd = [long]$req.hwnd }

    $resp = switch ($cmd) {
      "ping" { @{ ok = $true } }
      "snapshot" { Handle-Snapshot $hwnd }
      "focus_prompt" { Handle-FocusPrompt $hwnd }
      "invoke_send" { Handle-InvokeSend $hwnd }
      "new_chat" { Handle-NewChat $hwnd }
      "invoke_last_copy" { Handle-InvokeLastCopy $hwnd }
      "extract_last_text" { Handle-ExtractLastText $hwnd }
      "quit" { @{ ok = $true } }
      default { @{ ok = $false; error = "unknown_cmd" } }
    }
    [Console]::Out.WriteLine(($resp | ConvertTo-Json -Compress -Depth 5))
    [Console]::Out.Flush()
    if ($cmd -eq "quit") { break }
  } catch {
    $errObj = @{ ok = $false; error = $_.Exception.Message }
    [Console]::Out.WriteLine(($errObj | ConvertTo-Json -Compress))
    [Console]::Out.Flush()
  }
}
