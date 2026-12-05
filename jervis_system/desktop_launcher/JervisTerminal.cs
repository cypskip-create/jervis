using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;

namespace JervisTerminalLauncher
{
    internal static class Program
    {
        private const string AppUserModelId = "Jervis.AutonomousTerminal.Desktop.2";
        private const string MutexName = "Local\\JervisTerminalDesktopSingleInstance_v2";

        [DllImport("shell32.dll", SetLastError = true)]
        private static extern void SetCurrentProcessExplicitAppUserModelID(
            [MarshalAs(UnmanagedType.LPWStr)] string AppID);

        private delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);

        [DllImport("user32.dll")]
        private static extern bool EnumWindows(EnumWindowsProc enumProc, IntPtr lParam);

        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        private static extern int GetWindowText(IntPtr hWnd, StringBuilder lpString, int nMaxCount);

        [DllImport("user32.dll")]
        private static extern bool IsWindowVisible(IntPtr hWnd);

        [DllImport("user32.dll")]
        private static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);

        [DllImport("user32.dll")]
        private static extern bool SetForegroundWindow(IntPtr hWnd);

        private static bool FocusExistingWindow()
        {
            IntPtr found = IntPtr.Zero;
            EnumWindows((hWnd, lParam) =>
            {
                if (!IsWindowVisible(hWnd)) return true;
                var sb = new StringBuilder(256);
                GetWindowText(hWnd, sb, sb.Capacity);
                string title = sb.ToString();
                if (title.StartsWith("Jervis Terminal", StringComparison.OrdinalIgnoreCase))
                {
                    found = hWnd;
                    return false;
                }
                return true;
            }, IntPtr.Zero);

            if (found != IntPtr.Zero)
            {
                ShowWindow(found, 9); // SW_RESTORE
                SetForegroundWindow(found);
                return true;
            }
            return false;
        }

        private static string ExtractJsonString(string json, string key)
        {
            var m = Regex.Match(json, "\"" + Regex.Escape(key) + "\"\\s*:\\s*\"((?:\\\\.|[^\"\\\\])*)\"");
            if (!m.Success) return "";
            return Regex.Unescape(m.Groups[1].Value);
        }

        [STAThread]
        private static int Main(string[] args)
        {
            try
            {
                SetCurrentProcessExplicitAppUserModelID(AppUserModelId);
            }
            catch { }

            bool createdNew;
            using (var mutex = new Mutex(true, MutexName, out createdNew))
            {
                if (!createdNew)
                {
                    if (FocusExistingWindow())
                    {
                        return 0;
                    }
                }

                string exeDir = AppDomain.CurrentDomain.BaseDirectory;
                string configPath = Path.Combine(exeDir, "install.json");
                string workspaceRoot = exeDir;
                string pythonw = "";
                string pythonPath = "";
                string port = "8790";

                if (File.Exists(configPath))
                {
                    string json = File.ReadAllText(configPath, Encoding.UTF8);
                    string w = ExtractJsonString(json, "workspace_root");
                    string py = ExtractJsonString(json, "pythonw");
                    string pp = ExtractJsonString(json, "pythonpath");
                    string pt = ExtractJsonString(json, "port");
                    if (!string.IsNullOrEmpty(w)) workspaceRoot = w;
                    if (!string.IsNullOrEmpty(py)) pythonw = py;
                    if (!string.IsNullOrEmpty(pp)) pythonPath = pp;
                    if (!string.IsNullOrEmpty(pt)) port = pt;
                }

                if (string.IsNullOrEmpty(pythonw) || !File.Exists(pythonw))
                {
                    string candidate = Path.Combine(workspaceRoot, ".venv", "Scripts", "pythonw.exe");
                    if (File.Exists(candidate)) pythonw = candidate;
                }
                if (string.IsNullOrEmpty(pythonPath))
                {
                    pythonPath = Path.Combine(workspaceRoot, "jervis_system", "src");
                }

                if (string.IsNullOrEmpty(pythonw) || !File.Exists(pythonw))
                {
                    MessageBox.Show(
                        "Could not locate Jervis Python runtime (.venv\\Scripts\\pythonw.exe).\n\n" +
                        "Workspace: " + workspaceRoot + "\nRe-run Install_Jervis_Desktop.ps1 to repair.",
                        "Jervis Terminal — Runtime Not Found",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Error
                    );
                    return 1;
                }

                var psi = new ProcessStartInfo
                {
                    FileName = pythonw,
                    Arguments = "-m jervis_os --desktop --port " + port,
                    WorkingDirectory = workspaceRoot,
                    UseShellExecute = false,
                    CreateNoWindow = true,
                };
                psi.EnvironmentVariables["PYTHONPATH"] = pythonPath;
                psi.EnvironmentVariables["PYTHONUNBUFFERED"] = "1";

                try
                {
                    using (Process proc = Process.Start(psi))
                    {
                        if (proc != null)
                        {
                            // Keep single-instance mutex alive while the desktop app runs
                            proc.WaitForExit();
                        }
                    }
                    return 0;
                }
                catch (Exception ex)
                {
                    MessageBox.Show(
                        "Failed to launch Jervis Terminal:\n\n" + ex.Message,
                        "Jervis Terminal — Launch Error",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Error
                    );
                    return 1;
                }
            }
        }
    }
}
