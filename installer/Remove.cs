using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Security.Cryptography;
using System.Windows.Forms;
using Microsoft.Win32;

// Uninstall.exe：只刪除未經變更的程式檔（program.lst 列出路徑與雜湊），其餘本機資料移到「保留資料」資料夾。
// 1.3 起：AI 語氣範例與個人設定（名字、簽名）直接刪除，AI 加購包（模型與執行檔）一併移除。
internal class Remove
{
	public const string Reg = "Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\OutlookAIManager.Run5";

	// 安裝位置可自選：以登錄的 InstallLocation 為準，沒有登錄才用預設位置。下面仍會核對本程式就是那裡的 Uninstall.exe。
	public static readonly string Root = InstallRoot();

	private static string InstallRoot()
	{
		try
		{
			using (RegistryKey k = Registry.CurrentUser.OpenSubKey(Reg))
			{
				string p = k == null ? null : k.GetValue("InstallLocation") as string;
				if (!string.IsNullOrEmpty(p) && Path.IsPathRooted(p)) return Path.GetFullPath(p).TrimEnd('\\');
			}
		}
		catch { }
		return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "OutlookAIManager");
	}

	private static readonly string Exe = Path.Combine(Root, "Uninstall.exe");

	private static string Hash(string path)
	{
		using (SHA256 sha = SHA256.Create())
		using (FileStream s = File.OpenRead(path))
		{
			return BitConverter.ToString(sha.ComputeHash(s)).Replace("-", "");
		}
	}

	private static void Safe(string dir)
	{
		if ((File.GetAttributes(dir) & FileAttributes.ReparsePoint) != 0)
		{
			throw new IOException("安裝目錄含重新導向連結，已停止。");
		}
	}

	private static bool Same(string a, string b)
	{
		return string.Equals(a, b, StringComparison.OrdinalIgnoreCase);
	}

	private static void CheckPath(string root, string path)
	{
		string text = Path.GetFullPath(path);
		if (!text.StartsWith(root + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
		{
			throw new IOException("路徑不符。");
		}
		while (!Same(text, root))
		{
			if (Directory.Exists(text) || File.Exists(text)) Safe(text);
			text = Path.GetDirectoryName(text);
		}
		Safe(root);
	}

	public static List<string> Files(string root)
	{
		List<string> list = new List<string>();
		using (StreamReader r = new StreamReader(Assembly.GetExecutingAssembly().GetManifestResourceStream("program.lst")))
		{
			string line;
			while ((line = r.ReadLine()) != null)
			{
				if (line.Length < 66) continue;
				string full = Path.GetFullPath(Path.Combine(root, line.Substring(65)));
				CheckPath(root, full);
				if (File.Exists(full) && Same(Hash(full), line.Substring(0, 64))) list.Add(full);
			}
		}
		return list;
	}

	private static void RemoveLink(string lnkPath, string target)
	{
		if (!File.Exists(lnkPath)) return;
		Safe(lnkPath);
		dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell", true));
		dynamic lnk = shell.CreateShortcut(lnkPath);
		if (Same((string)lnk.TargetPath, target)) File.Delete(lnkPath);
	}

	private static void RemoveLinks()
	{
		string exe = Path.Combine(Root, "RUN_5.exe");
		using (RegistryKey k = Registry.CurrentUser.OpenSubKey("Software\\Microsoft\\Windows\\CurrentVersion\\Run", true))
		{
			if (k != null && Same(k.GetValue("OutlookAIManager.Run5") as string, "\"" + exe + "\" /login"))
			{
				k.DeleteValue("OutlookAIManager.Run5", false);
			}
		}
		foreach (Environment.SpecialFolder folder in new Environment.SpecialFolder[] { Environment.SpecialFolder.DesktopDirectory, Environment.SpecialFolder.Programs })
		{
			RemoveLink(Path.Combine(Environment.GetFolderPath(folder), "Outlook AI 秘書 RUN_5.lnk"), exe);
		}
		RemoveLink(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "AI語氣回信設定.lnk"), Path.Combine(Root, "local_ai\\AI語氣回信設定.cmd"));
	}

	// AI 語氣回信：個人語氣範例、名字與簽名不留存；AI 加購包（約 4.7 GB）一併移除。
	private static void RemoveTone(string root)
	{
		foreach (string rel in new string[] { "local_ai\\tone\\user.json", "local_ai\\tone\\pool.bin", "local_ai\\tone\\pool.bin.tmp", "local_ai\\tone\\user.json.tmp", "local_ai\\tone\\asked.txt" })
		{
			string p = Path.Combine(root, rel);
			CheckPath(root, p);
			if (File.Exists(p)) File.Delete(p);
		}
		foreach (string rel in new string[] { "local_ai\\bin", "local_ai\\models" })
		{
			string d = Path.Combine(root, rel);
			CheckPath(root, d);
			if (Directory.Exists(d)) Directory.Delete(d, true);
		}
	}

	public static void DeleteListed(string root, List<string> files)
	{
		HashSet<string> dirs = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
		foreach (string file in files)
		{
			CheckPath(root, file);
			File.Delete(file);
			string d = Path.GetDirectoryName(file);
			while (!Same(d, root))
			{
				dirs.Add(d);
				d = Path.GetDirectoryName(d);
			}
		}
		List<string> list = new List<string>(dirs);
		list.Sort((a, b) => b.Length - a.Length);
		foreach (string item in list)
		{
			if (Directory.Exists(item) && Directory.GetFileSystemEntries(item).Length == 0) Directory.Delete(item, false);
		}
	}

	private static void Go()
	{
		CheckPath(Root, Exe);
		if (!Same(Hash(Exe), Hash(Application.ExecutablePath)))
		{
			throw new Exception("請從已安裝的同仁版執行。");
		}
		using (RegistryKey k = Registry.CurrentUser.OpenSubKey(Reg))
		{
			if (k == null || !Same(k.GetValue("InstallLocation") as string, Root))
			{
				throw new Exception("請先用新版安裝檔修復解除安裝登錄。");
			}
		}
		foreach (Process p in Process.GetProcessesByName("RUN_5"))
		{
			try
			{
				if (Same(p.MainModule.FileName, Path.Combine(Root, "RUN_5.exe")))
				{
					throw new IOException("請右鍵點通知區域的信封，選「結束 RUN_5」再重試。");
				}
			}
			catch (Win32Exception) { }
			catch (InvalidOperationException) { }
		}
		string kept = Root + "-保留資料-" + DateTime.Now.ToString("yyyyMMdd-HHmmss");
		if (Directory.Exists(kept)) throw new Exception("請稍後重試。");
		string lockPath = Path.Combine(Root, "phase3\\session.lock");
		CheckPath(Root, lockPath);
		using (File.Exists(lockPath) ? File.Open(lockPath, FileMode.Open, FileAccess.ReadWrite, FileShare.None) : null)
		{
			List<string> files = Files(Root);
			RemoveLinks();
			RemoveTone(Root);
			DeleteListed(Root, files);
		}
		Directory.Move(Root, kept);
		string copy = Path.Combine(kept, "Uninstall.exe");
		if (Same(Hash(copy), Hash(Application.ExecutablePath))) File.Delete(copy);
		Registry.CurrentUser.DeleteSubKey(Reg, false);
		MessageBox.Show("已解除安裝。Outlook 郵件、草稿與 AI秘書 資料夾均未變動。\nAI 語氣範例與 AI 模型已刪除。\n本機設定、紀錄和其他保留檔案位於\n" + kept, "Outlook AI 秘書");
	}

	[STAThread]
	private static void Main(string[] args)
	{
		try
		{
			if (args.Length == 2 && args[0] == "/finish")
			{
				int pid = int.Parse(args[1]);
				try
				{
					if (!Process.GetProcessById(pid).WaitForExit(15000)) throw new Exception("解除安裝程式尚未退出。");
				}
				catch (ArgumentException) { }
				Go();
				return;
			}
			if (!Same(Application.ExecutablePath, Exe))
			{
				throw new Exception("請從 Windows 已安裝的應用程式執行。");
			}
			if (MessageBox.Show("請先在信封圖示選「結束 RUN_5」。\n\n要移除同仁版程式、捷徑及登入啟動設定嗎？\nAI 語氣範例與 AI 模型會刪除，其他本機資料另存保留。Outlook 中的郵件、草稿與 AI秘書 資料夾均會保留。", "解除安裝 Outlook AI 秘書", MessageBoxButtons.YesNo, MessageBoxIcon.Question, MessageBoxDefaultButton.Button2) == DialogResult.Yes)
			{
				string tmp = Path.Combine(Path.GetTempPath(), "Run5-Remove-" + Guid.NewGuid().ToString("N") + ".exe");
				File.Copy(Exe, tmp, false);
				ProcessStartInfo psi = new ProcessStartInfo(tmp, "/finish " + Process.GetCurrentProcess().Id);
				psi.WorkingDirectory = Path.GetTempPath();
				psi.UseShellExecute = false;
				Process.Start(psi);
			}
		}
		catch (Exception ex)
		{
			MessageBox.Show("解除安裝未完成。請確認 RUN_5 已結束，稍後重試。\n" + ex.Message, "Outlook AI 秘書");
		}
	}
}
