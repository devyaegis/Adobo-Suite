# Adds the Adobo Suite to Windows like any other app: a Start menu folder "Adobo Suite" (Sarsa, Kulo, Hain) and a
# Sarsa shortcut on the desktop. install.ps1 runs this for you. Run it again after moving the suite folder.
#   powershell -ExecutionPolicy Bypass -File make-shortcuts.ps1            add or update the shortcuts
#   powershell -ExecutionPolicy Bypass -File make-shortcuts.ps1 -Remove    take them away again
param([switch]$Remove, [switch]$NoDesktop)
$ErrorActionPreference = "Stop"
$Suite = $PSScriptRoot
$Menu = Join-Path ([Environment]::GetFolderPath("Programs")) "Adobo Suite"
$DesktopLink = Join-Path ([Environment]::GetFolderPath("Desktop")) "Sarsa.lnk"

if ($Remove) {
    Remove-Item -Recurse -Force $Menu -ErrorAction SilentlyContinue
    Remove-Item -Force $DesktopLink -ErrorAction SilentlyContinue
    Write-Host "Removed the Adobo Suite shortcuts."
    exit 0
}

$Pyw = Join-Path $Suite ".venv\Scripts\pythonw.exe"
$Py = Join-Path $Suite ".venv\Scripts\python.exe"
if (-not (Test-Path $Pyw)) { Write-Host "Run install.ps1 first."; exit 1 }
$Icons = Join-Path $Suite ".venv\icons"
& $Py (Join-Path $Suite "make_icons.py") | Out-Null
if ($LASTEXITCODE -ne 0) { Write-Host "Couldn't make the icons."; exit 1 }

# A shortcut that also carries the app's taskbar ID, so the running window, its taskbar button and a pinned shortcut
# are one and the same app (not "Python").
Add-Type -Language CSharp @"
using System;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;
using System.Text;

namespace AdoboSuite {
  [ComImport, Guid("000214F9-0000-0000-C000-000000000046"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IShellLinkW {
    void GetPath([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder f, int cch, IntPtr fd, uint flags);
    void GetIDList(out IntPtr pidl);
    void SetIDList(IntPtr pidl);
    void GetDescription([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder s, int cch);
    void SetDescription([MarshalAs(UnmanagedType.LPWStr)] string s);
    void GetWorkingDirectory([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder s, int cch);
    void SetWorkingDirectory([MarshalAs(UnmanagedType.LPWStr)] string s);
    void GetArguments([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder s, int cch);
    void SetArguments([MarshalAs(UnmanagedType.LPWStr)] string s);
    void GetHotkey(out short k);
    void SetHotkey(short k);
    void GetShowCmd(out int c);
    void SetShowCmd(int c);
    void GetIconLocation([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder s, int cch, out int i);
    void SetIconLocation([MarshalAs(UnmanagedType.LPWStr)] string s, int i);
    void SetRelativePath([MarshalAs(UnmanagedType.LPWStr)] string s, uint r);
    void Resolve(IntPtr hwnd, uint flags);
    void SetPath([MarshalAs(UnmanagedType.LPWStr)] string s);
  }

  [ComImport, Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IPropertyStore {
    void GetCount(out uint n);
    void GetAt(uint i, out PropertyKey k);
    void GetValue(ref PropertyKey k, out PropVariant v);
    void SetValue(ref PropertyKey k, ref PropVariant v);
    void Commit();
  }

  [StructLayout(LayoutKind.Sequential, Pack = 4)]
  public struct PropertyKey { public Guid fmtid; public uint pid; }

  [StructLayout(LayoutKind.Explicit)]
  public struct PropVariant {
    [FieldOffset(0)] public ushort vt;
    [FieldOffset(8)] public IntPtr p;
    [FieldOffset(16)] public IntPtr pad;
  }

  public static class Shortcut {
    public static void Create(string lnk, string target, string args, string dir, string icon, string desc, string appId) {
      var link = (IShellLinkW)Activator.CreateInstance(Type.GetTypeFromCLSID(new Guid("00021401-0000-0000-C000-000000000046")));
      link.SetPath(target);
      link.SetArguments(args);
      link.SetWorkingDirectory(dir);
      link.SetIconLocation(icon, 0);
      link.SetDescription(desc);
      if (!string.IsNullOrEmpty(appId)) {
        var store = (IPropertyStore)link;
        var key = new PropertyKey { fmtid = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), pid = 5 };
        var v = new PropVariant { vt = 31, p = Marshal.StringToCoTaskMemUni(appId) };   // VT_LPWSTR
        try { store.SetValue(ref key, ref v); store.Commit(); } finally { Marshal.FreeCoTaskMem(v.p); }
      }
      ((IPersistFile)link).Save(lnk, true);
    }
  }
}
"@

New-Item -ItemType Directory -Force $Menu | Out-Null
$apps = @(
    @{ Name = "Sarsa"; Args = "-m sarsa --app"; Dir = "sarsa"; Id = "Adobo.Sarsa"; Desc = "Your learning hub: skills, curricula and your contribution chart" },
    @{ Name = "Kulo"; Args = "-m kulo"; Dir = "kulo"; Id = "Adobo.Kulo"; Desc = "Read, highlight and annotate PDFs" },
    @{ Name = "Hain"; Args = "-m hain"; Dir = "hain"; Id = "Adobo.Hain"; Desc = "Write papers; cite and check your sources" }
)
foreach ($a in $apps) {
    $ico = Join-Path $Icons ($a.Name.ToLower() + ".ico")
    [AdoboSuite.Shortcut]::Create((Join-Path $Menu ($a.Name + ".lnk")), $Pyw, $a.Args, (Join-Path $Suite $a.Dir), $ico, $a.Desc, $a.Id)
}
if (-not $NoDesktop) {
    [AdoboSuite.Shortcut]::Create($DesktopLink, $Pyw, "-m sarsa --app", (Join-Path $Suite "sarsa"), (Join-Path $Icons "sarsa.ico"), $apps[0].Desc, "")
}
Write-Host "Shortcuts ready: Start menu > Adobo Suite (Sarsa, Kulo, Hain)$(if (-not $NoDesktop) { ', and Sarsa on the desktop' })."
