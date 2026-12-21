<#
Captures every page of the Power BI report into docs/images/ as PNG files.

Run on Windows with Power BI Desktop installed, from the repository root:
    powershell -ExecutionPolicy Bypass -File scripts/capture_pages.ps1

It opens the project if needed, selects each page tab through Windows UI Automation,
waits until every visual is drawn and stable, and crops the window to the page.
The images in docs/images/ are only replaced when all the pages are complete: if a visual
stays empty (for example, a new clone that was never refreshed), the script stops.
Nothing is saved or changed in the report. Keep the window maximized; if it is minimized, the script shows it again.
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
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int command);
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

    // True when the box (in page units, 1280 wide) has enough pixels that are not background.
    public static bool HasContent(Bitmap b, double x, double y, double w, double h) {
        double k = b.Width / 1280.0;
        int x0 = (int)(x * k) + 4, y0 = (int)(y * k) + 4;
        int x1 = Math.Min((int)((x + w) * k) - 4, b.Width), y1 = Math.Min((int)((y + h) * k) - 4, b.Height);
        int seen = 0, marks = 0;
        for (int i = y0; i < y1; i += 2)
            for (int j = x0; j < x1; j += 2) {
                Color c = b.GetPixel(j, i);
                seen++;
                if (Math.Min(c.R, Math.Min(c.G, c.B)) < 200) marks++;
            }
        return seen > 0 && marks > seen * 0.005;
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
    # The click can take a moment: wait until the tab really is the selected one
    $selection = $null
    if ($tab.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$selection)) {
        $limit = (Get-Date).AddSeconds(15)
        while (-not $selection.Current.IsSelected) {
            if ((Get-Date) -gt $limit) { return $false }
            Start-Sleep -Milliseconds 300
        }
    }
    return $true
}

function Get-ImageHash([System.Drawing.Bitmap]$Image) {
    $stream = New-Object System.IO.MemoryStream
    $Image.Save($stream, [System.Drawing.Imaging.ImageFormat]::Png)
    $sha = [System.Security.Cryptography.SHA256]::Create()
    return [BitConverter]::ToString($sha.ComputeHash($stream.ToArray()))
}

# Areas that must not be empty: below the title in charts and tables, the whole box in cards
function Get-VisualArea([string]$PageId) {
    Get-ChildItem (Join-Path $pagesFolder "$PageId/visuals/*/visual.json") | ForEach-Object {
        $item = Get-Content $_.FullName -Raw -Encoding UTF8 | ConvertFrom-Json
        $titleHeight = switch ($item.visual.visualType) {
            "card" { 0 }
            { $_ -in "clusteredBarChart", "clusteredColumnChart", "scatterChart" } { 48 }
            { $_ -in "tableEx", "pivotTable" } { 80 }
            default { -1 }
        }
        if ($titleHeight -ge 0) {
            [pscustomobject]@{
                Name = $item.name; X = $item.position.x; Y = $item.position.y + $titleHeight
                Width = $item.position.width; Height = $item.position.height - $titleHeight
            }
        }
    }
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
# A minimized window captures as blank: show it again without taking the focus (4 = SW_SHOWNOACTIVATE)
function Show-ReportWindow { if ([PageCapture]::IsIconic($handle)) { [void][PageCapture]::ShowWindow($handle, 4); Start-Sleep 2 } }
Show-ReportWindow
$window = [System.Windows.Automation.AutomationElement]::FromHandle($handle)
$header = [System.Drawing.ColorTranslator]::FromHtml("#0F2F57")
$temporary = Join-Path ([System.IO.Path]::GetTempPath()) ("pages_" + [guid]::NewGuid())
New-Item -ItemType Directory -Force $temporary | Out-Null

$saved = @{}
$order = (Get-Content (Join-Path $pagesFolder "pages.json") -Raw -Encoding UTF8 | ConvertFrom-Json).pageOrder
foreach ($id in $order) {
    $name = (Get-Content (Join-Path $pagesFolder "$id/page.json") -Raw -Encoding UTF8 | ConvertFrom-Json).displayName
    if (-not (Select-ReportPage $window $name)) { throw "Page tab '$name' not found." }
    Start-Sleep -Milliseconds 2500
    $areas = @(Get-VisualArea $id)
    $empty = @()
    # Visuals load at different speeds: wait until none is empty and three captures are equal
    $limit = (Get-Date).AddSeconds($TimeoutSeconds)
    $previous = $null; $equal = 0
    while ($equal -lt 2) {
        if ((Get-Date) -gt $limit) { Remove-Item $temporary -Recurse; throw "Page '$name' did not finish loading in time. Empty visuals: $($empty -join ', '). Same image as another page: $repeated. Refresh the data in Power BI and run again. No image was replaced." }
        Show-ReportWindow
        $full = [PageCapture]::Window($handle)
        $area = [PageCapture]::FindPage($full, $header)
        if ($area.IsEmpty) { $full.Dispose(); $equal = 0; Start-Sleep 1; continue }
        $page = $full.Clone($area, $full.PixelFormat); $full.Dispose()
        $empty = @($areas | Where-Object { -not [PageCapture]::HasContent($page, $_.X, $_.Y, $_.Width, $_.Height) } | ForEach-Object Name)
        # A capture equal to another page's means the page has not switched yet
        $repeated = $saved.ContainsKey((Get-ImageHash $page))
        if ($empty.Count -eq 0 -and -not $repeated -and $previous -and [PageCapture]::Same($previous, $page)) { $equal++ } else { $equal = 0 }
        if ($previous) { $previous.Dispose() }
        $previous = $page
        Start-Sleep -Milliseconds 900
    }
    $saved[(Get-ImageHash $previous)] = $id
    $file = Join-Path $temporary "$id.png"
    $previous.Save($file, [System.Drawing.Imaging.ImageFormat]::Png)
    Write-Host ("{0}: {1}x{2}, {3} visuals checked" -f $name, $previous.Width, $previous.Height, $areas.Count)
    $previous.Dispose()
}
New-Item -ItemType Directory -Force $target | Out-Null
Move-Item (Join-Path $temporary "*.png") $target -Force
Remove-Item $temporary
Write-Host "Images saved in $target"
[void](Select-ReportPage $window (Get-Content (Join-Path $pagesFolder "$($order[0])/page.json") -Raw -Encoding UTF8 | ConvertFrom-Json).displayName)
