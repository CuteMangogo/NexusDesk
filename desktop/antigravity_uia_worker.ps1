# Persistent Windows UI Automation worker for Antigravity (Antigravity.exe).
# Pure ASCII script (all CJK literals use .NET \uXXXX regex escapes for PowerShell 5.1 safety).
# Protocol: UTF-8 JSON-lines over stdin/stdout.

$ErrorActionPreference = 'SilentlyContinue'
[Console]::InputEncoding  = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)

Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes

$UIA_Root_Cache = @{}

function Get-AgyRoot([long]$hwnd) {
    if ($hwnd -le 0) { return $null }
    try {
        $el = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]$hwnd)
        if ($null -eq $el) { return $null }
        if (-not $UIA_Root_Cache.ContainsKey($hwnd)) {
            $docCond = New-Object System.Windows.Automation.PropertyCondition(
                [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
                [System.Windows.Automation.ControlType]::Document
            )
            $docs = $el.FindAll([System.Windows.Automation.TreeScope]::Descendants, $docCond)
            foreach ($d in $docs) {
                try { $null = [System.Windows.Automation.TreeWalker]::ControlViewWalker.GetFirstChild($d) } catch {}
            }
            Start-Sleep -Milliseconds 650
            $probe = $el.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
            if ($probe.Count -gt 20) {
                $UIA_Root_Cache[$hwnd] = $true
            }
        }
        return $el
    } catch {
        return $null
    }
}

function Rect-Obj($r) {
    if ($null -eq $r -or [double]::IsInfinity($r.X) -or [double]::IsInfinity($r.Width)) { return $null }
    return @{ x = [int]$r.X; y = [int]$r.Y; w = [int]$r.Width; h = [int]$r.Height }
}

function Norm-Title([string]$s) {
    if ([string]::IsNullOrWhiteSpace($s)) { return '' }
    return ($s.Trim() -replace '\s+', ' ').ToLowerInvariant()
}

function Match-Title([string]$cand, [string]$target) {
    $a = Norm-Title $cand
    $b = Norm-Title $target
    if (-not $a -or -not $b) { return $false }
    if ($a -eq $b) { return $true }
    if ($b.Length -ge 4 -and $a.StartsWith($b)) { return $true }
    if ($a.Length -ge 4 -and $b.StartsWith($a)) { return $true }
    return $false
}

function Get-CurrentConvTitle($root) {
    $txtCond = New-Object System.Windows.Automation.PropertyCondition(
        [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
        [System.Windows.Automation.ControlType]::Text
    )
    $texts = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $txtCond)
    foreach ($t in $texts) {
        try {
            $nm = [string]$t.Current.Name
            if ($nm -match '^Conversation:\s*(.+)$') {
                return $Matches[1].Trim()
            }
        } catch {}
    }
    return ''
}

function Handle-SelectConversation([long]$hwnd, [string]$targetTitle) {
    $root = Get-AgyRoot $hwnd
    if ($null -eq $root) { return @{ ok = $false; error = 'invalid_hwnd' } }

    $current = Get-CurrentConvTitle $root
    if ($targetTitle -and (Match-Title $current $targetTitle)) {
        return @{ ok = $true; already_open = $true; current = $current }
    }

    $linkCond = New-Object System.Windows.Automation.PropertyCondition(
        [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
        [System.Windows.Automation.ControlType]::Hyperlink
    )
    $links = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $linkCond)
    $best = $null
    $bestRect = $null
    foreach ($el in $links) {
        try {
            $nm = [string]$el.Current.Name
            if (-not $nm) { continue }
            $r = $el.Current.BoundingRectangle
            if ([double]::IsInfinity($r.Width) -or $r.Width -lt 40 -or $r.Height -lt 18) { continue }
            if (Match-Title $nm $targetTitle) {
                $best = $el
                $bestRect = Rect-Obj $r
                break
            }
        } catch {}
    }

    if ($null -eq $best) {
        return @{ ok = $false; error = 'conversation_not_found'; current = $current }
    }

    $invoked = $false
    try {
        $pat = $best.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern)
        if ($pat) {
            $pat.Invoke()
            $invoked = $true
        }
    } catch {}
    return @{ ok = $true; already_open = $false; invoked = $invoked; rect = $bestRect; current = $current }
}

function Handle-FocusInput([long]$hwnd) {
    $root = Get-AgyRoot $hwnd
    if ($null -eq $root) { return @{ ok = $false; error = 'invalid_hwnd' } }

    $winRect = $root.Current.BoundingRectangle
    $minY = if (-not [double]::IsInfinity($winRect.Y) -and $winRect.Height -gt 200) {
        $winRect.Y + $winRect.Height * 0.45
    } else { 0 }

    $c1 = New-Object System.Windows.Automation.PropertyCondition(
        [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
        [System.Windows.Automation.ControlType]::ComboBox
    )
    $c2 = New-Object System.Windows.Automation.PropertyCondition(
        [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
        [System.Windows.Automation.ControlType]::Edit
    )
    $cond = New-Object System.Windows.Automation.OrCondition($c1, $c2)
    $items = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cond)

    $best = $null
    $bestScore = -1
    $bestRect = $null
    foreach ($el in $items) {
        try {
            $r = $el.Current.BoundingRectangle
            if ([double]::IsInfinity($r.Width) -or $r.Width -lt 140 -or $r.Height -lt 22) { continue }
            if ($r.Y -lt $minY) { continue }
            $nm = [string]$el.Current.Name
            $score = 1
            if ($nm -match '\u6d88\u606f\u8f93\u5165\u6846|Message input|Ask anything|\u8f93\u5165') {
                $score = 10
            }
            if ($score -gt $bestScore -or ($score -eq $bestScore -and $null -ne $bestRect -and $r.Y -gt $bestRect.y)) {
                $best = $el
                $bestScore = $score
                $bestRect = Rect-Obj $r
            }
        } catch {}
    }

    if ($null -eq $best) {
        return @{ ok = $false; error = 'input_not_found' }
    }
    $focused = $false
    try {
        $best.SetFocus()
        $focused = $true
    } catch {}
    return @{ ok = $true; focused = $focused; rect = $bestRect }
}

function Handle-InvokeSend([long]$hwnd) {
    $root = Get-AgyRoot $hwnd
    if ($null -eq $root) { return @{ ok = $false; error = 'invalid_hwnd' } }

    $winRect = $root.Current.BoundingRectangle
    $minY = if (-not [double]::IsInfinity($winRect.Y) -and $winRect.Height -gt 200) {
        $winRect.Y + $winRect.Height * 0.55
    } else { 0 }

    $btnCond = New-Object System.Windows.Automation.PropertyCondition(
        [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
        [System.Windows.Automation.ControlType]::Button
    )
    $btns = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $btnCond)
    foreach ($b in $btns) {
        try {
            if (-not $b.Current.IsEnabled) { continue }
            $r = $b.Current.BoundingRectangle
            if ([double]::IsInfinity($r.Width) -or $r.Width -le 0 -or $r.Y -lt $minY) { continue }
            $nm = [string]$b.Current.Name
            if ($nm -match '^(Send|Submit|\u53d1\u9001)(\s|$)') {
                $pat = $b.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern)
                if ($pat) {
                    $pat.Invoke()
                    return @{ ok = $true; name = $nm }
                }
            }
        } catch {}
    }
    return @{ ok = $false; error = 'send_button_not_found' }
}

while ($true) {
    $line = [Console]::In.ReadLine()
    if ($null -eq $line) { break }
    $trimmed = $line.Trim()
    if (-not $trimmed) { continue }
    $resp = $null
    try {
        $req = $trimmed | ConvertFrom-Json
        $cmd = [string]$req.cmd
        $hwnd = [long]($req.hwnd)
        switch ($cmd) {
            'ping' { $resp = @{ ok = $true } }
            'select_conversation' { $resp = Handle-SelectConversation $hwnd ([string]$req.title) }
            'focus_input' { $resp = Handle-FocusInput $hwnd }
            'invoke_send' { $resp = Handle-InvokeSend $hwnd }
            'quit' { break }
            default { $resp = @{ ok = $false; error = "unknown_cmd:$cmd" } }
        }
    } catch {
        $resp = @{ ok = $false; error = $_.Exception.Message }
    }
    if ($null -eq $resp) { break }
    [Console]::Out.WriteLine(($resp | ConvertTo-Json -Compress -Depth 6))
    [Console]::Out.Flush()
}
