using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Security.Cryptography;
using System.Windows.Forms;
using Microsoft.Win32;

// Uninstall.exe：預設把安裝資料夾整個刪掉（程式、設定、紀錄、學習資料、AI 語氣範例與 AI 模型），電腦上不留東西。
// 選「保留我的設定和學習資料」時：只刪程式檔（program.lst 列出路徑與雜湊），資料留在原處，重新安裝時直接沿用。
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

	// 保留資料時留下的記號與登錄，重新安裝時用來找回原位置。
	public const string KeptMark = "保留資料.txt";
	public const string KeptReg = "Software\\OutlookAIManager";

	// 整個資料夾刪除；遇到重新導向連結（junction／symlink）只刪連結本身，不跟進去。
	private static void DeleteTree(string dir)
	{
		foreach (string f in Directory.GetFiles(dir))
		{
			File.SetAttributes(f, FileAttributes.Normal);
			File.Delete(f);
		}
		foreach (string d in Directory.GetDirectories(dir))
		{
			if ((File.GetAttributes(d) & FileAttributes.ReparsePoint) != 0) Directory.Delete(d, false);
			else DeleteTree(d);
		}
		Directory.Delete(dir, false);
	}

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
		string exe = Path.Combine(Root, "OutlookAISecretary.exe");
		string oldExe = Path.Combine(Root, "RUN_5.exe");
		using (RegistryKey k = Registry.CurrentUser.OpenSubKey("Software\\Microsoft\\Windows\\CurrentVersion\\Run", true))
		{
			if (k != null && (Same(k.GetValue("OutlookAIManager.Run5") as string, "\"" + exe + "\" /login") || Same(k.GetValue("OutlookAIManager.Run5") as string, "\"" + oldExe + "\" /login")))
			{
				k.DeleteValue("OutlookAIManager.Run5", false);
			}
		}
		foreach (Environment.SpecialFolder folder in new Environment.SpecialFolder[] { Environment.SpecialFolder.DesktopDirectory, Environment.SpecialFolder.Programs })
		{
			RemoveLink(Path.Combine(Environment.GetFolderPath(folder), "Outlook AI 秘書 RUN_5.lnk"), oldExe);
			RemoveLink(Path.Combine(Environment.GetFolderPath(folder), "Outlook AI 秘書.lnk"), oldExe);
			RemoveLink(Path.Combine(Environment.GetFolderPath(folder), "Outlook AI 秘書.lnk"), exe);
		}
		RemoveLink(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "AI語氣回信設定.lnk"), Path.Combine(Root, "local_ai\\AI語氣回信設定.cmd"));
		RemoveLink(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "Outlook AI 秘書 使用說明.lnk"), Path.Combine(Root, "使用說明.html"));
	}

	// AI 語氣回信：個人語氣範例、名字與簽名不留存；AI 模型（約 4.7 GB）一併移除。
	private static void RemoveTone(string root)
	{
		foreach (string rel in new string[] { "local_ai\\tone\\user.json", "local_ai\\tone\\pool.bin", "local_ai\\tone\\pool.bin.tmp", "local_ai\\tone\\user.json.tmp", "local_ai\\tone\\asked.txt", "local_ai\\tone\\pack-source.txt" })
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

	// 選用：把 Outlook 裡的「AI秘書」「AI秘書早報」資料夾移到「刪除的郵件」（可從那裡救回）。
	// 只刪 progress.json 記錄的那兩個資料夾，且名稱必須相符。
	private static string RemoveMailFolders()
	{
		string progress = Path.Combine(Root, "app\\core\\progress.json");
		if (!File.Exists(progress)) return "\n沒有找到資料夾紀錄，Outlook 資料夾未變動。";
		string text = File.ReadAllText(progress);
		object app = Activator.CreateInstance(Type.GetTypeFromProgID("Outlook.Application"));
		object ns = Call(app, "GetNamespace", "MAPI");
		string note = "";
		foreach (string[] f in new string[][] { new string[] { "briefFolder", "AI秘書早報" }, new string[] { "aiDraftFolder", "AI秘書" } })
		{
			string id = Field(text, f[0]);
			if (id == null) continue;
			try
			{
				object folder = Call(ns, "GetFolderFromID", id);
				if ((string)folder.GetType().InvokeMember("Name", BindingFlags.GetProperty, null, folder, null) != f[1])
				{
					note += "\n「" + f[1] + "」已改名，未刪除。";
					continue;
				}
				Call(folder, "Delete");
				note += "\n「" + f[1] + "」已移到「刪除的郵件」。";
			}
			catch
			{
				note += "\n「" + f[1] + "」找不到或無法刪除，未變動。";
			}
		}
		return note;
	}

	private static string Field(string json, string name)
	{
		System.Text.RegularExpressions.Match m = System.Text.RegularExpressions.Regex.Match(json, "\"" + name + "\"\\s*:\\s*\"([0-9A-Fa-f]+)\"");
		return m.Success ? m.Groups[1].Value : null;
	}

	private static object Call(object o, string method, params object[] args)
	{
		return o.GetType().InvokeMember(method, BindingFlags.InvokeMethod, null, o, args);
	}

	private static void Go(bool mailFolders, bool keepData)
	{
		CheckPath(Root, Exe);
		if (!Same(Hash(Exe), Hash(Application.ExecutablePath)))
		{
			throw new Exception("請從已安裝的 Outlook AI 秘書執行。");
		}
		using (RegistryKey k = Registry.CurrentUser.OpenSubKey(Reg))
		{
			if (k == null || !Same(k.GetValue("InstallLocation") as string, Root))
			{
				throw new Exception("請先用新版安裝檔修復解除安裝登錄。");
			}
		}
		List<Process> procs = new List<Process>(Process.GetProcessesByName("OutlookAISecretary"));
		procs.AddRange(Process.GetProcessesByName("RUN_5"));
		foreach (Process p in procs)
		{
			try
			{
				if (Same(p.MainModule.FileName, Path.Combine(Root, "OutlookAISecretary.exe")) || Same(p.MainModule.FileName, Path.Combine(Root, "RUN_5.exe")))
				{
					throw new IOException("請右鍵點通知區域的信封，選「結束 Outlook AI 秘書」再重試。");
				}
			}
			catch (Win32Exception) { }
			catch (InvalidOperationException) { }
		}
		string lockPath = Path.Combine(Root, "app\\habits\\session.lock");
		CheckPath(Root, lockPath);
		Safe(Root);
		string folderNote = "";
		using (File.Exists(lockPath) ? File.Open(lockPath, FileMode.Open, FileAccess.ReadWrite, FileShare.None) : null)
		{
			List<string> files = Files(Root);
			if (mailFolders) { try { folderNote = RemoveMailFolders(); } catch { folderNote = "\nOutlook 無法連線，AI秘書 資料夾未變動。"; } }
			RemoveLinks();
			DeleteListed(Root, files);
		}
		Registry.CurrentUser.DeleteSubKey(Reg, false);
		string mail = mailFolders ? folderNote.TrimStart('\n') : "Outlook 郵件、草稿與 AI秘書 資料夾均未變動。";
		if (keepData)
		{
			if (File.Exists(Exe)) File.Delete(Exe);
			File.WriteAllText(Path.Combine(Root, KeptMark), "Outlook AI 秘書解除安裝時保留的設定與學習資料（" + DateTime.Now.ToString("yyyy-MM-dd HH:mm") + "）。\r\n重新安裝到同一個位置會直接沿用；不需要了可以整個資料夾刪掉。\r\n", System.Text.Encoding.UTF8);
			using (RegistryKey k = Registry.CurrentUser.CreateSubKey(KeptReg)) k.SetValue("KeptData", Root);
			MessageBox.Show("已解除安裝。" + mail + "\n\n你的設定和學習資料留在\n" + Root + "\n重新安裝時會直接沿用。", "Outlook AI 秘書");
			return;
		}
		string left = "";
		try { DeleteTree(Root); }
		catch (Exception ex) { left = "\n\n有少數檔案正在使用中，沒有刪掉，可以稍後手動刪除：\n" + Root + "\n（" + ex.Message + "）"; }
		try { Registry.CurrentUser.DeleteSubKeyTree(KeptReg, false); } catch { }
		MessageBox.Show("已解除安裝，這台電腦上的程式、設定、紀錄、學習資料、AI 語氣範例與 AI 模型都已刪除。" + mail + left, "Outlook AI 秘書");
	}

	// 解除安裝前的確認畫面：兩個選項預設都不勾。
	private static bool Ask(out bool keep, out bool folders)
	{
		Form f = new Form();
		f.Text = "解除安裝 Outlook AI 秘書";
		try { f.Icon = System.Drawing.Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }
		f.Font = new System.Drawing.Font("Microsoft JhengHei UI", 10);
		f.FormBorderStyle = FormBorderStyle.FixedDialog;
		f.MaximizeBox = false; f.MinimizeBox = false;
		f.StartPosition = FormStartPosition.CenterScreen;
		f.ClientSize = new System.Drawing.Size(500, 300);
		Label l = new Label();
		l.Text = "請先在通知區域的信封圖示選「結束 Outlook AI 秘書」。\n\n解除安裝會把這台電腦上的 Outlook AI 秘書全部刪除：程式、捷徑、登入啟動、設定、紀錄、學習資料、AI 語氣範例與 AI 模型。Outlook 裡的郵件和草稿不受影響。";
		l.SetBounds(20, 16, 460, 110);
		CheckBox k = new CheckBox();
		k.Text = "保留我的設定和學習資料，之後重新安裝時沿用";
		k.SetBounds(20, 130, 460, 28);
		Label n = new Label();
		n.Text = "Outlook 裡的「AI秘書」「AI秘書早報」資料夾會保留，重新安裝時直接沿用。";
		n.ForeColor = System.Drawing.Color.DimGray;
		n.SetBounds(20, 170, 460, 44);
		Button ok = new Button();
		ok.Text = "解除安裝"; ok.DialogResult = DialogResult.OK; ok.SetBounds(270, 248, 100, 34);
		Button no = new Button();
		no.Text = "取消"; no.DialogResult = DialogResult.Cancel; no.SetBounds(380, 248, 100, 34);
		f.Controls.AddRange(new Control[] { l, k, n, ok, no });
		f.AcceptButton = no; f.CancelButton = no;
		bool go = f.ShowDialog() == DialogResult.OK;
		keep = k.Checked; folders = false;
		return go;
	}

	[STAThread]
	private static void Main(string[] args)
	{
		try
		{
			if (args.Length >= 2 && args[0] == "/finish")
			{
				int pid = int.Parse(args[1]);
				try
				{
					if (!Process.GetProcessById(pid).WaitForExit(15000)) throw new Exception("解除安裝程式尚未退出。");
				}
				catch (ArgumentException) { }
				Go(Array.IndexOf(args, "/folders") > 1, Array.IndexOf(args, "/keep") > 1);
				return;
			}
			if (!Same(Application.ExecutablePath, Exe))
			{
				throw new Exception("請從 Windows 已安裝的應用程式執行。");
			}
			bool keep, folders;
			if (Ask(out keep, out folders))
			{
				string tmp = Path.Combine(Path.GetTempPath(), "Run5-Remove-" + Guid.NewGuid().ToString("N") + ".exe");
				File.Copy(Exe, tmp, false);
				ProcessStartInfo psi = new ProcessStartInfo(tmp,"/finish " + Process.GetCurrentProcess().Id + (folders ? " /folders" : "") + (keep ? " /keep" : ""));
				psi.WorkingDirectory = Path.GetTempPath();
				psi.UseShellExecute = false;
				Process.Start(psi);
			}
		}
		catch (Exception ex)
		{
			MessageBox.Show("解除安裝未完成。請確認秘書已結束，稍後重試。\n" + ex.Message, "Outlook AI 秘書");
		}
	}
}
