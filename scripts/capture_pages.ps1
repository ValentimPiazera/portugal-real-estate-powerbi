<#
Captures every page of the Power BI report into docs/images/ as PNG files.

Run on Windows with Power BI Desktop installed, from the repository root:
    powershell -ExecutionPolicy Bypass -File scripts/capture_pages.ps1

It opens the project if needed, selects each page tab through Windows UI Automation,
waits until the visuals stop changing and crops the window to the page.
Nothing is saved or changed in the report. Keep the window maximized and not minimized.
#>
param(
    [string]$Output = "docs/images",
    [int]$TimeoutSeconds = 40
)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$project = Join-Path $root "powerbi/portugal-real-estate.pbip"
$pagesFolder = Join-Path $root "powerbi/portugal-real-estate.Report/definition/pages"
$target = Join-Path $root $Output

Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes, System.Drawing
Add-Type -ReferencedAssemblies System.Drawing @"
using System;
using System.Drawing;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;
public static class PageCapture {
    [StructLayout(LayoutKind.Sequential)] struct RECT { public int L, T, R, B; }
    [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr h, out RECT r);
    [DllImport("user32.dll")] static extern bool PrintWindow(IntPtr h, IntPtr dc, uint flags);
    [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
    [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();

    public static Bitmap Window(IntPtr h) {
        RECT r; GetWindowRect(h, out r);
        var bmp = new Bitmap(r.R - r.L, r.B - r.T, PixelFormat.Format32bppArgb);
        using (var g = Graphics.FromImage(bmp)) {
            IntPtr dc = g.GetHdc();
            PrintWindow(h, dc, 2);  // 2 = include hardware-accelerated content
            g.ReleaseHdc(dc);
        }
        return bmp;
    }

    // The page starts at the header band, the widest run of its color (16:9 page).
    public static Rectangle FindPage(Bitmap b, Color header) {
        int best = 0, bx = 0, by = 0;
        for (int y = 0; y < b.Height; y++) {
            int run = 0;
            for (int x = 0; x < b.Width; x++) {
                Color c = b.GetPixel(x, y);
                bool same = Math.Abs(c.R - header.R) < 6 && Math.Abs(c.G - header.G) < 6 && Math.Abs(c.B - header.B) < 6;
                run = same ? run + 1 : 0;
                if (run > best) { best = run; bx = x - run + 1; by = y; }
            }
            if (best > 400 && y > by + 2) break;  // first rows of the band are enough
        }
        if (best <= 400) return Rectangle.Empty;
        int height = Math.Min((int)Math.Round(best * 9.0 / 16.0), b.Height - by);
        return new Rectangle(bx, by, best, height);
    }

    public static bool Same(Bitmap a, Bitmap b) {
        if (a.Width != b.Width || a.Height != b.Height) return false;
        for (int y = 0; y < a.Height; y += 3)
            for (int x = 0; x < a.Width; x += 3)
                if (a.GetPixel(x, y) != b.GetPixel(x, y)) return false;
        return true;
    }
}
"@
[void][PageCapture]::SetProcessDPIAware()

function Get-ReportWindow {
    Get-Process PBIDesktop -ErrorAction SilentlyContinue |
        Where-Object { $_.MainWindowTitle -like "*portugal-real-estate*" } | Select-Object -First 1
}

function Select-ReportPage([System.Windows.Automation.AutomationElement]$Window, [string]$Name) {
    $type = New-Object System.Windows.Automation.PropertyCondition(
        [System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::TabItem)
    $title = New-Object System.Windows.Automation.PropertyCondition(
        [System.Windows.Automation.AutomationElement]::NameProperty, $Name)
    $both = New-Object System.Windows.Automation.AndCondition($type, $title)
    $tab = $Window.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $both)
    if (-not $tab) { return $false }
    $pattern = $null
    if ($tab.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$pattern)) { $pattern.Invoke() }
    elseif ($tab.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$pattern)) { $pattern.Select() }
    else { return $false }
    return $true
}

$process = Get-ReportWindow
if (-not $process) {
    Write-Host "Opening the project in Power BI Desktop..."
    Start-Process $project
    $limit = (Get-Date).AddSeconds($TimeoutSeconds)
    while (-not $process) {
        if ((Get-Date) -gt $limit) { throw "Power BI Desktop did not open the project in time." }
        Start-Sleep 1
        $process = Get-ReportWindow
    }
    Start-Sleep 8
}
$handle = $process.MainWindowHandle
if ([PageCapture]::IsIconic($handle)) { throw "The Power BI window is minimized. Restore it and run again." }
$window = [System.Windows.Automation.AutomationElement]::FromHandle($handle)
$header = [System.Drawing.ColorTranslator]::FromHtml("#0F2F57")
New-Item -ItemType Directory -Force $target | Out-Null

$order = (Get-Content (Join-Path $pagesFolder "pages.json") -Raw -Encoding UTF8 | ConvertFrom-Json).pageOrder
foreach ($id in $order) {
    $name = (Get-Content (Join-Path $pagesFolder "$id/page.json") -Raw -Encoding UTF8 | ConvertFrom-Json).displayName
    if (-not (Select-ReportPage $window $name)) { throw "Page tab '$name' not found." }
    Start-Sleep -Milliseconds 2500
    # Visuals load at different speeds: wait for three equal captures in a row
    $limit = (Get-Date).AddSeconds($TimeoutSeconds)
    $previous = $null; $equal = 0
    while ($equal -lt 2) {
        if ((Get-Date) -gt $limit) { throw "Page '$name' did not finish loading in time." }
        $full = [PageCapture]::Window($handle)
        $area = [PageCapture]::FindPage($full, $header)
        if ($area.IsEmpty) { $full.Dispose(); $equal = 0; Start-Sleep 1; continue }
        $page = $full.Clone($area, $full.PixelFormat); $full.Dispose()
        if ($previous -and [PageCapture]::Same($previous, $page)) { $equal++ } else { $equal = 0 }
        if ($previous) { $previous.Dispose() }
        $previous = $page
        Start-Sleep -Milliseconds 900
    }
    $file = Join-Path $target "$id.png"
    $previous.Save($file, [System.Drawing.Imaging.ImageFormat]::Png)
    Write-Host ("{0}: {1}x{2} -> {3}" -f $name, $previous.Width, $previous.Height, $file)
    $previous.Dispose()
}
[void](Select-ReportPage $window (Get-Content (Join-Path $pagesFolder "$($order[0])/page.json") -Raw -Encoding UTF8 | ConvertFrom-Json).displayName)
