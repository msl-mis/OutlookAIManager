using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Security.Cryptography;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Win32;

// Outlook AI 秘書 同仁版安裝程式。由 1.2 安裝程式還原後改寫，1.3 起加入「AI 語氣回信（選用）」一頁。
// 內嵌資源：team.zip（程式）、remove（Uninstall.exe）、folder（FolderInit.ps1）、guide（使用說明）。
internal class Setup : Form
{
	private const string reg = "Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\OutlookAIManager.Run5";

	private const string PackName = "AI Model";

	private const string OldPackName = "AI加購包"; // 舊名稱，仍然接受

	private const string AppName = "OutlookAIManager";

	private static readonly string DefaultTarget = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), AppName);

	private const string Features = "主要功能\n・整理收件匣新信，在本機分析並建立回覆草稿\n・案件追蹤、追問提醒及 AI秘書早報（選用）\n・AI 語氣回信：學你寄出的信的語氣改寫草稿（選用）\n・草稿由你核對收件人及附件後自行寄出";

	// 已安裝過就沿用登錄的安裝位置（可能不是預設位置）。
	private string target = Installed() ?? DefaultTarget;

	private Label where;

	private static string Installed()
	{
		try
		{
			using (RegistryKey k = Registry.CurrentUser.OpenSubKey(reg))
			{
				string p = k == null ? null : k.GetValue("InstallLocation") as string;
				if (!string.IsNullOrEmpty(p) && ExeIn(p) != null) return p;
			}
			// 上次解除安裝時選了保留資料：裝回同一個位置，直接沿用。
			using (RegistryKey k = Registry.CurrentUser.OpenSubKey(KeptReg))
			{
				string p = k == null ? null : k.GetValue("KeptData") as string;
				if (!string.IsNullOrEmpty(p) && File.Exists(Path.Combine(p, KeptMark))) return p;
			}
		}
		catch { }
		return null;
	}

	// 自選安裝位置：選一個資料夾，程式裝在它底下的 OutlookAIManager。
	// 不必管理員權限，所以只接受目前使用者能寫入的本機磁碟；不接受網路路徑、Program Files、Windows 及雲端同步資料夾。
	private static string CheckTarget(string parent)
	{
		string full = Path.GetFullPath(parent);
		if (full.StartsWith("\\\\")) return "請選本機磁碟，不能裝在網路路徑。";
		DriveInfo drive = new DriveInfo(Path.GetPathRoot(full));
		if (drive.DriveType != DriveType.Fixed) return "請選本機硬碟，不能裝在隨身碟或網路磁碟。";
		foreach (Environment.SpecialFolder sf in new Environment.SpecialFolder[] { Environment.SpecialFolder.ProgramFiles, Environment.SpecialFolder.ProgramFilesX86, Environment.SpecialFolder.Windows })
		{
			string sp = Environment.GetFolderPath(sf);
			if (sp.Length > 0 && (full + "\\").StartsWith(sp + "\\", StringComparison.OrdinalIgnoreCase)) return "Program Files 及 Windows 資料夾需要管理員權限，請選其他位置。";
		}
		foreach (string v in new string[] { "OneDrive", "OneDriveCommercial", "OneDriveConsumer" })
		{
			string sp = Environment.GetEnvironmentVariable(v);
			if (!string.IsNullOrEmpty(sp) && (full + "\\").StartsWith(sp.TrimEnd('\\') + "\\", StringComparison.OrdinalIgnoreCase)) return "OneDrive 會同步並鎖住檔案，請選不在 OneDrive 裡的位置。";
		}
		string dest = Path.Combine(full, AppName);
		if (dest.Length > 80) return "路徑太長，請選短一點的位置（例如 D:\\Apps）。";
		if (Directory.Exists(dest) || File.Exists(dest)) return "這裡已經有 " + AppName + " 資料夾，請換一個位置。";
		try
		{
			string probe = Path.Combine(full, "." + Guid.NewGuid().ToString("N").Substring(0, 8) + ".tmp");
			File.WriteAllText(probe, "");
			File.Delete(probe);
		}
		catch
		{
			return "目前帳戶不能寫入這個資料夾，請選其他位置。";
		}
		return null;
	}

	private void PickTarget()
	{
		using (FolderBrowserDialog d = new FolderBrowserDialog())
		{
			d.Description = "選擇要安裝的位置（會在裡面建立 " + AppName + " 資料夾）";
			d.ShowNewFolderButton = true;
			d.SelectedPath = Path.GetDirectoryName(target);
			if (d.ShowDialog(this) != DialogResult.OK) return;
			string err = CheckTarget(d.SelectedPath);
			if (err != null)
			{
				MessageBox.Show(err, "安裝位置", MessageBoxButtons.OK, MessageBoxIcon.Warning);
				return;
			}
			target = Path.Combine(Path.GetFullPath(d.SelectedPath), AppName);
			where.Text = "安裝位置\n" + target;
		}
	}

	private Button next;

	private Button back;

	private CheckBox aut, desktop, all, labels, learning, tracking, history, agree, launch, ai;

	private int step;

	private bool busy;

	private static string Sha(string path)
	{
		using (FileStream s = File.OpenRead(path))
		using (SHA256 sha = SHA256.Create())
		{
			return BitConverter.ToString(sha.ComputeHash(s)).Replace("-", "");
		}
	}

	private static void Extra(string dir, string name, string resource)
	{
		string text = Path.Combine(dir, name);
		string tmp = text + "." + Guid.NewGuid().ToString("N") + ".tmp";
		using (Stream stream = Assembly.GetExecutingAssembly().GetManifestResourceStream(resource))
		using (FileStream destination = File.Open(tmp, FileMode.CreateNew, FileAccess.Write))
		{
			stream.CopyTo(destination);
		}
		if (File.Exists(text))
		{
			if (Sha(tmp) == Sha(text)) File.Delete(tmp);
			else File.Replace(tmp, text, text + ".backup-" + Guid.NewGuid().ToString("N"));
		}
		else
		{
			File.Move(tmp, text);
		}
	}

	public static void AddTools(string dir)
	{
		if ((File.GetAttributes(dir) & FileAttributes.ReparsePoint) != 0 || Sha(Path.Combine(dir, ExeName)) != Ver.Run5Sha || Sha(Path.Combine(dir, "app\\core\\start.ps1")) != Ver.StartSha)
		{
			throw new Exception("無法核實程式檔，未覆蓋設定。");
		}
		Extra(dir, "Uninstall.exe", "remove");
		Extra(dir, "FolderInit.ps1", "folder");
		Extra(dir, "使用說明.html", "guide");
	}

	private void Register()
	{
		using (RegistryKey k = Registry.CurrentUser.CreateSubKey(reg))
		{
			k.SetValue("DisplayName", "Outlook AI 秘書");
			k.SetValue("Publisher", "Outlook AI 秘書");
			k.SetValue("DisplayVersion", Ver.Version);
			k.SetValue("InstallLocation", target);
			k.SetValue("UninstallString", "\"" + Path.Combine(target, "Uninstall.exe") + "\"");
			k.SetValue("DisplayIcon", AppPath());
			k.SetValue("NoModify", 1);
			k.SetValue("NoRepair", 1);
		}
	}

	private int Folder()
	{
		ProcessStartInfo psi = new ProcessStartInfo(Path.Combine(target, "runtime\\pwsh\\pwsh.exe"), "-NoLogo -NoProfile -NonInteractive -STA -File \"" + Path.Combine(target, "FolderInit.ps1") + "\"");
		psi.WorkingDirectory = target;
		psi.UseShellExecute = false;
		psi.CreateNoWindow = true;
		psi.EnvironmentVariables["POWERSHELL_TELEMETRY_OPTOUT"] = "1";
		psi.EnvironmentVariables["POWERSHELL_UPDATECHECK"] = "Off";
		using (Process p = Process.Start(psi))
		{
			p.WaitForExit();
			return p.ExitCode;
		}
	}

	// 不另跳視窗：沒確認到就把原因寫進最後一頁，秘書啟動監控時會再試。
	private async Task<string> CheckFolder()
	{
		int code = await Task.Run(() => Folder());
		if (code == 15) { await Task.Delay(1500); code = await Task.Run(() => Folder()); }
		string why;
		switch (code)
		{
		case 0: return "\n已確認預設信箱有「AI秘書」郵件資料夾。";
		case 15: why = "秘書正在執行中。"; break;
		case 13: why = "發現多個 AI秘書 資料夾，請核對。"; break;
		case 12: why = "目前預設信箱與已綁定帳戶不同或不適用。"; break;
		case 11: why = "請開啟並登入 Classic Outlook。"; break;
		default: why = "請確認信箱權限及公司的執行原則。"; break;
		}
		return "\n尚未確認「AI秘書」資料夾（" + why + "），秘書啟動監控時會再試。";
	}

	private static void Safe(string f)
	{
		if ((File.GetAttributes(f) & FileAttributes.ReparsePoint) != 0)
		{
			throw new IOException("安裝位置含重新導向連結，請先核對。");
		}
	}

	// AI 模型已複製到本機的大型檔案：升級時整個資料夾搬到新版，不逐檔複製。
	// 與 Uninstall.exe 相同：保留資料的記號檔與登錄位置。
	private const string KeptMark = "保留資料.txt";
	private const string KeptReg = "Software\\OutlookAIManager";

	private static readonly string[] Moved = { "local_ai\\bin", "local_ai\\models" };

	private static HashSet<string> oldProgram;

	// 讀舊版 Uninstall.exe 內嵌的 program.lst（雜湊 + 相對路徑），回傳仍與清單相符的舊程式檔完整路徑。
	private static HashSet<string> OldProgramFiles(string root)
	{
		try
		{
			Assembly a = Assembly.ReflectionOnlyLoad(File.ReadAllBytes(Path.Combine(root, "Uninstall.exe")));
			HashSet<string> set = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
			using (Stream s = a.GetManifestResourceStream("program.lst"))
			using (StreamReader r = new StreamReader(s, System.Text.Encoding.UTF8))
			{
				string line;
				while ((line = r.ReadLine()) != null)
				{
					int sp = line.IndexOf(' ');
					if (sp <= 0) continue;
					string full = Path.GetFullPath(Path.Combine(root, line.Substring(sp + 1).Replace('/', '\\')));
					if (!full.StartsWith(root + "\\", StringComparison.OrdinalIgnoreCase) || !File.Exists(full)) continue;
					if (string.Equals(Sha(full), line.Substring(0, sp), StringComparison.OrdinalIgnoreCase)) set.Add(full);
				}
			}
			return set;
		}
		catch
		{
			return null;
		}
	}

	private static void Keep(string root, string src, string dest)
	{
		if (src == root) oldProgram = OldProgramFiles(root);
		Safe(src);
		foreach (string text in Directory.GetFiles(src))
		{
			Safe(text);
			string name = Path.GetFileName(text);
			if (name == "session.lock" || name == "settings.json" || name == "Uninstall.exe" || name == "run_5.cmd" || name.StartsWith("使用說明") || name.EndsWith("版更新說明.txt")) continue;
			// 舊版的程式檔（列在舊 Uninstall.exe 的清單裡且未經修改）不帶到新版，只保留使用者資料。
			if (oldProgram != null && oldProgram.Contains(text)) continue;
			string to = Path.Combine(dest, name);
			if (!File.Exists(to) || name == "local.json" || name == "calendar.json")
			{
				File.Copy(text, to, true);
			}
		}
		foreach (string dir in Directory.GetDirectories(src))
		{
			Safe(dir);
			string name = Path.GetFileName(dir);
			if (name == "runtime" || name == "__pycache__") continue;
			string rel = dir.Substring(root.Length).TrimStart('\\');
			if (Array.Exists(Moved, m => string.Equals(m, rel, StringComparison.OrdinalIgnoreCase))) continue;
			string to = Path.Combine(dest, name);
			Directory.CreateDirectory(to);
			Keep(root, dir, to);
		}
	}

	private static bool Known(string run5, string start)
	{
		foreach (string[] v in Ver.Upgradable)
		{
			if (run5 == v[0] && start == v[1]) return true;
		}
		return false;
	}

	public static void Upgrade(string root, bool optin)
	{
		Safe(root);
		// 更新前自動結束這個資料夾裡正在執行的秘書和它的背景程式，不用使用者自己去關。
		StopSecretary(root);
		CleanStale(root);
		// 別的程式（不是秘書）還站在這個資料夾裡：先說清楚是誰，不浪費時間解壓縮
		string holders = Holders(root);
		if (holders.Length > 0) throw new IOException("無法更新：安裝資料夾正被其他程式使用（" + holders + "）。請先關閉那個程式，再按「重試」。原本的安裝沒有變動。");
		Safe(Data(root, "app\\core"));
		Safe(Data(root, "app\\habits"));
		string settingsPath = Data(root, "app\\core\\settings.json");
		Safe(settingsPath);
		if (!Known(Sha(ExeIn(root) ?? Path.Combine(root, ExeName)), Sha(Data(root, "app\\core\\start.ps1"))))
		{
			throw new IOException("無法確認原程式版本，原檔案未變更。");
		}
		JavaScriptSerializer json = new JavaScriptSerializer();
		Dictionary<string, object> settings = json.Deserialize<Dictionary<string, object>>(File.ReadAllText(settingsPath));
		if (!settings.ContainsKey("teamMode") || !object.Equals(settings["teamMode"], true))
		{
			throw new Exception("無法辨識原本安裝的版本，原檔案未變更。");
		}
		if (optin) settings["learning"] = true;
		settings["caseTracking"] = optin;
		string id = Guid.NewGuid().ToString("N");
		string fresh = root + ".new-" + id.Substring(0, 8);
		string backup = root + "-升級備份-" + DateTime.Now.ToString("yyyyMMdd-HHmmss") + "-" + id.Substring(0, 6);
		string lockPath = Data(root, "app\\habits\\session.lock");
		List<string[]> moved = new List<string[]>();
		try
		{
			using (File.Exists(lockPath) ? File.Open(lockPath, FileMode.Open, FileAccess.ReadWrite, FileShare.None) : null)
			{
				Unpack(fresh, json.Serialize(settings));
				Keep(root, root, fresh);
				Migrate(fresh);
				foreach (string m in Moved)
				{
					string from = Path.Combine(root, m), to = Path.Combine(fresh, m);
					if (Directory.Exists(from) && !Directory.Exists(to))
					{
						Safe(from);
						Directory.CreateDirectory(Path.GetDirectoryName(to));
						Directory.Move(from, to);
						moved.Add(new string[] { to, from });
					}
				}
			}
			MoveRetry(root, backup);
		}
		catch (Exception ex)
		{
			// 原安裝完全不變：搬過去的 AI 模型搬回來，刪掉沒用到的新版暫存資料夾
			foreach (string[] m in moved) Directory.Move(m[0], m[1]);
			try { if (Directory.Exists(fresh)) DeleteTree(fresh); } catch { }
			throw Busy(ex, root);
		}
		try
		{
			MoveRetry(fresh, root);
		}
		catch (Exception ex)
		{
			Directory.Move(backup, root);
			foreach (string[] m in moved) Directory.Move(m[0], m[1]);
			try { if (Directory.Exists(fresh)) DeleteTree(fresh); } catch { }
			throw Busy(ex, root);
		}
		// 資料都已帶到新版，舊版備份不留在電腦上。
		try { DeleteTree(backup); } catch { }
	}

	// 執行檔放在安裝資料夾裡的程式：秘書主程式、背景的 PowerShell／Python、AI 語氣用的 llama-server。
	private static List<Process> ProcessesUnder(string root)
	{
		string prefix = Path.GetFullPath(root).TrimEnd('\\') + "\\";
		List<Process> list = new List<Process>();
		int self = Process.GetCurrentProcess().Id;
		foreach (Process p in Process.GetProcesses())
		{
			if (p.Id == self) continue;
			try
			{
				string file = p.MainModule.FileName;
				if (file != null && file.StartsWith(prefix, StringComparison.OrdinalIgnoreCase)) list.Add(p);
			}
			catch (Win32Exception) { }
			catch (InvalidOperationException) { }
		}
		return list;
	}

	// 先結束通知區域的秘書；背景程式發現秘書結束後會自己收尾，給它一點時間，還沒結束的才強制結束。
	public static void StopSecretary(string root)
	{
		string exe = ExeIn(root);
		foreach (Process p in ProcessesUnder(root))
		{
			string name = p.ProcessName;
			if (name.Equals("OutlookAISecretary", StringComparison.OrdinalIgnoreCase) || name.Equals("RUN_5", StringComparison.OrdinalIgnoreCase))
			{
				try { p.Kill(); p.WaitForExit(5000); } catch { }
			}
		}
		DateTime until = DateTime.Now.AddSeconds(60);
		while (ProcessesUnder(root).Count > 0 && DateTime.Now < until) System.Threading.Thread.Sleep(1000);
		foreach (Process p in ProcessesUnder(root))
		{
			try { p.Kill(); p.WaitForExit(5000); } catch { }
		}
		if (ProcessesUnder(root).Count > 0) throw new IOException("秘書的背景程式無法結束。請重新開機後再執行更新。");
	}

	// 之前更新失敗留下的暫存資料夾（安裝資料夾名稱 + .new-8 碼）：裡面只有新版程式和資料的副本，可以刪。
	private static void CleanStale(string root)
	{
		string full = Path.GetFullPath(root).TrimEnd('\\');
		string parent = Path.GetDirectoryName(full);
		string name = Path.GetFileName(full);
		if (parent == null) return;
		foreach (string d in Directory.GetDirectories(parent, name + ".new-*"))
		{
			string tail = Path.GetFileName(d).Substring(name.Length + 5);
			if (tail.Length != 8) continue;
			bool hex = true;
			foreach (char c in tail) if (!Uri.IsHexDigit(c)) hex = false;
			if (!hex || (File.GetAttributes(d) & FileAttributes.ReparsePoint) != 0) continue;
			try { DeleteTree(d); } catch { }
		}
	}

	// 防毒軟體或檔案索引可能短暫開著檔案：搬資料夾失敗時等一下再試幾次。
	private static void MoveRetry(string from, string to)
	{
		for (int i = 0; ; i++)
		{
			try
			{
				Directory.Move(from, to);
				return;
			}
			catch (IOException)
			{
				if (i >= 9) throw;
				System.Threading.Thread.Sleep(2000);
			}
		}
	}

	// 「檔案正在使用中」改成看得懂的說明，並列出還開著的程式。
	private static Exception Busy(Exception ex, string root)
	{
		if (!(ex is IOException) || ex.Message.Contains("秘書")) return ex;
		string who = Holders(root);
		return new IOException("安裝資料夾裡有檔案正被其他程式使用" + (who.Length > 0 ? "（" + who + "）" : "") + "。請關閉開著這個資料夾的檔案總管視窗或其他程式後按「重試」；仍不行請重新開機再更新。原本的安裝沒有變動。", ex);
	}

	// 其他程式把工作資料夾設在安裝資料夾裡（例如開著這個資料夾的開發工具）：列出程式名稱和啟動它的程式。
	private static string Holders(string root)
	{
		string prefix = Path.GetFullPath(root).TrimEnd('\\') + "\\";
		List<string> names = new List<string>();
		foreach (Process p in ProcessesUnder(root)) if (!names.Contains(p.ProcessName)) names.Add(p.ProcessName);
		int self = Process.GetCurrentProcess().Id;
		foreach (Process p in Process.GetProcesses())
		{
			if (p.Id == self) continue;
			string cwd = ProcCwd.Get(p.Id);
			if (cwd == null || !(cwd.TrimEnd('\\') + "\\").StartsWith(prefix, StringComparison.OrdinalIgnoreCase)) continue;
			string name = p.ProcessName;
			string top = TopApp(p.Id);
			if (top != null && !top.Equals(name, StringComparison.OrdinalIgnoreCase)) name = top + " 的 " + name;
			if (!names.Contains(name)) names.Add(name);
		}
		return names.Count > 0 ? "仍在使用：" + string.Join("、", names.ToArray()) : "";
	}

	// 往上找啟動它的應用程式（略過 cmd、PowerShell、uv 這類中間程式），方便使用者知道要關哪一個。
	private static string TopApp(int pid)
	{
		try
		{
			string found = null;
			for (int i = 0; i < 8; i++)
			{
				int parent = ProcCwd.Parent(pid);
				if (parent == 0) break;
				string name;
				try { name = Process.GetProcessById(parent).ProcessName; } catch { break; }
				if (name.Equals("explorer", StringComparison.OrdinalIgnoreCase) || name.Equals("svchost", StringComparison.OrdinalIgnoreCase)) break;
				if (!System.Text.RegularExpressions.Regex.IsMatch(name, "^(cmd|conhost|powershell|pwsh|uv|uvx|python|pythonw|node|windows-mcp)$", System.Text.RegularExpressions.RegexOptions.IgnoreCase)) found = name;
				pid = parent;
			}
			return found;
		}
		catch { return null; }
	}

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

	private bool Restoring()
	{
		return File.Exists(Path.Combine(target, KeptMark)) && ExeIn(target) == null;
	}

	// 沿用上次解除安裝時保留的設定和學習資料：裝好新程式，再把保留的資料帶進來。
	public static void Restore(string root, string settings)
	{
		Safe(root);
		string id = Guid.NewGuid().ToString("N");
		string fresh = root + ".new-" + id.Substring(0, 8);
		string old = root + ".old-" + id.Substring(0, 8);
		Unpack(fresh, settings);
		Keep(root, root, fresh);
		Migrate(fresh);
		foreach (string m in Moved)
		{
			string from = Path.Combine(root, m), to = Path.Combine(fresh, m);
			if (Directory.Exists(from) && !Directory.Exists(to))
			{
				Safe(from);
				Directory.CreateDirectory(Path.GetDirectoryName(to));
				Directory.Move(from, to);
			}
		}
		string mark = Path.Combine(fresh, KeptMark);
		if (File.Exists(mark)) File.Delete(mark);
		Directory.Move(root, old);
		Directory.Move(fresh, root);
		try { DeleteTree(old); } catch { }
		try { Registry.CurrentUser.DeleteSubKeyTree(KeptReg, false); } catch { }
	}

	// ---------- AI 語氣回信（選用） ----------

	private static string ExeDir()
	{
		return Path.GetDirectoryName(Application.ExecutablePath);
	}

	// 找 AI 模型：安裝檔旁邊，或安裝目錄裡的「AI Model」資料夾（舊名「AI加購包」也接受）。
	private string pickedPack;

	private string FindPack()
	{
		if (pickedPack != null && File.Exists(Path.Combine(pickedPack, "SHA256SUMS.txt"))) return pickedPack;
		foreach (string d in new string[] { Path.Combine(ExeDir(), PackName), Path.Combine(target, PackName), Path.Combine(ExeDir(), OldPackName), Path.Combine(target, OldPackName) })
		{
			if (File.Exists(Path.Combine(d, "SHA256SUMS.txt"))) return d;
		}
		try
		{
			string remembered = File.ReadAllText(Path.Combine(target, "local_ai\\tone\\pack-source.txt")).Trim();
			if (remembered.Length > 0 && File.Exists(Path.Combine(remembered, "SHA256SUMS.txt"))) return remembered;
		}
		catch { }
		return null;
	}

	private bool PackInstalled()
	{
		string models = Path.Combine(target, "local_ai\\models");
		return Directory.Exists(models) && Directory.GetFiles(models, "*.gguf").Length > 0;
	}

	[System.Runtime.InteropServices.DllImport("kernel32.dll")]
	private static extern bool IsProcessorFeaturePresent(int feature);

	private bool hwDefaulted;

	// 本地 AI 模型的硬體檢查：回傳 { 結果(ok/slow/no), 硬體資訊, 判斷說明 }。
	// AI 在 CPU 上執行（不用顯示卡）：需要 AVX 指令（建議 AVX2）、記憶體至少 8 GB（建議 16 GB）、磁碟約 6 GB。
	private string[] Hardware(double ram)
	{
		string cpu = "";
		try
		{
			using (RegistryKey k = Registry.LocalMachine.OpenSubKey("HARDWARE\\DESCRIPTION\\System\\CentralProcessor\\0"))
				cpu = ((k == null ? "" : k.GetValue("ProcessorNameString") as string) ?? "").Trim();
		}
		catch { }
		int threads = Environment.ProcessorCount;
		bool avx = IsProcessorFeaturePresent(39), avx2 = IsProcessorFeaturePresent(40);
		double free = 0;
		try { free = Math.Round(new DriveInfo(Path.GetPathRoot(target)).AvailableFreeSpace / 1073741824.0, 1); } catch { }
		string info = "硬體檢查\n處理器：" + (cpu.Length > 0 ? cpu : "未知") + "（" + threads + " 執行緒，" + (avx2 ? "支援 AVX2" : avx ? "只支援 AVX，不支援 AVX2" : "不支援 AVX") + "）\n"
			+ "記憶體：" + ram + " GB　　安裝磁碟剩餘：" + free + " GB（需要約 6 GB）";
		List<string> no = new List<string>(), slow = new List<string>();
		if (!avx) no.Add("處理器不支援 AVX 指令，AI 模型無法在這台電腦執行");
		if (ram < 7.5) no.Add("記憶體不到 8 GB，載入 AI 模型後電腦會很吃力");
		if (free > 0 && free < 6) no.Add("磁碟剩餘空間不足 6 GB");
		if (no.Count > 0) return new string[] { "no", info, "判斷：不適合安裝本地 AI 模型。" + string.Join("；", no.ToArray()) + "。\n秘書其他功能照常使用，回覆草稿用原本的範本。" };
		if (!avx2) slow.Add("處理器不支援 AVX2");
		if (ram < 15.5) slow.Add("記憶體低於建議的 16 GB");
		if (threads < 6) slow.Add("處理器執行緒少於 6");
		if (slow.Count > 0) return new string[] { "slow", info, "判斷：可以安裝，但會比較慢（" + string.Join("、", slow.ToArray()) + "）。\n每封回信約 40 秒到 2 分鐘；AI 寫信時 Outlook 和 Excel 偶爾會變慢，記憶體不夠時會自動改用範本草稿。仍要安裝請勾選上面的選項。" };
		return new string[] { "ok", info, "判斷：適合安裝。每封回信約 20 到 40 秒，AI 在背景寫，不影響你操作。" };
	}

	private static double RamGB()
	{
		return Math.Round(new Microsoft.VisualBasic.Devices.ComputerInfo().TotalPhysicalMemory / 1073741824.0, 1);
	}

	// 記住 AI Model 的位置，之後設定畫面與秘書第一次啟動都會用它（不必再找一次）。
	private void RememberPack(string pack)
	{
		if (pack == null) return;
		try { File.WriteAllText(Path.Combine(target, "local_ai\\tone\\pack-source.txt"), pack, new System.Text.UTF8Encoding(false)); } catch { }
	}

	// ---------- 安裝流程裡的「AI 語氣回信設定」一步 ----------
	// 畫面在這裡；讀 Outlook、複製模型、建立語氣範例交給 local_ai\enable.ps1（沒有視窗，逐行回報進度）。

	private string RunTone(string args, Action<string, int, int> onProgress)
	{
		ProcessStartInfo psi = new ProcessStartInfo(Path.Combine(target, "runtime\\pwsh\\pwsh.exe"), "-NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File \"" + Path.Combine(target, "local_ai\\enable.ps1") + "\" " + args);
		psi.WorkingDirectory = Path.Combine(target, "local_ai");
		psi.UseShellExecute = false;
		psi.CreateNoWindow = true;
		psi.RedirectStandardOutput = true;
		psi.StandardOutputEncoding = new System.Text.UTF8Encoding(false);
		psi.EnvironmentVariables["POWERSHELL_TELEMETRY_OPTOUT"] = "1";
		psi.EnvironmentVariables["POWERSHELL_UPDATECHECK"] = "Off";
		string last = "FAIL|0|0|設定程式沒有回應。";
		using (Process p = Process.Start(psi))
		{
			string line;
			while ((line = p.StandardOutput.ReadLine()) != null)
			{
				string[] f = line.Split(new char[] { '|' }, 4);
				if (f.Length < 4) continue;
				if (f[0] == "PROG")
				{
					int v, m;
					int.TryParse(f[1], out v);
					int.TryParse(f[2], out m);
					if (onProgress != null) onProgress(f[3], v, m);
				}
				else last = line;
			}
			p.WaitForExit();
		}
		return last;
	}

	// 最後一頁：完成訊息顯示在同一個視窗裡，不另外跳視窗。
	private void Finish(string message, bool start)
	{
		busy = false;
		Controls.Clear();
		Desk.Text(this, "完成", 20, 45, true);
		Desk.Text(this, message, 74, 380, false);
		Button close = Desk.Btn(this, start ? "關閉並啟動秘書" : "關閉", 288, 473, 190);
		close.Click += (s, e) => Close();
		// 按按鈕或視窗右上角的 × 都一樣：要啟動的就把秘書開起來（更新後一律重新啟動）
		if (start)
		{
			FormClosed += (s, e) =>
			{
				try
				{
					if (Running().Length == 0)
					{
						ProcessStartInfo psi = new ProcessStartInfo(AppPath());
						psi.WorkingDirectory = target;
						Process.Start(psi);
					}
				}
				catch { }
			};
		}
	}

	private void Asked()
	{
		try { File.WriteAllText(Path.Combine(target, "local_ai\\tone\\asked.txt"), DateTime.Now.ToString("s")); } catch { }
	}

	private async void AiPage(string pack, string done, bool start)
	{
		busy = true;
		Controls.Clear();
		Desk.Text(this, updating ? "AI 語氣回信設定" : "4 / 4   AI 語氣回信設定", 20, 45, true);
		Label wait = Desk.Text(this, "程式已經裝好了。正在讀取 Outlook，準備 AI 語氣回信設定，請稍候…", 74, 60, false);
		string res = await Task.Run(() => RunTone("-Probe", null));
		Controls.Remove(wait);
		string[] f = res.Split(new char[] { '|' }, 4);
		Button skip = Desk.Btn(this, "之後再設定", 24, 473, 140);
		skip.Click += (s, e) => { Asked(); Finish(done + "\n\nAI 語氣回信還沒設定，之後可從開始功能表的「AI語氣回信設定」設定。", start); };
		if (f[0] != "PROBE")
		{
			Desk.Text(this, "沒辦法讀取 Outlook：" + (f.Length > 3 ? f[3] : res) + "\n\n請確認 Classic Outlook 已開啟並登入，再按「重試」。", 74, 120, false).ForeColor = System.Drawing.Color.DarkRed;
			Button retry = Desk.Btn(this, "重試", 315, 473, 153);
			retry.Click += (s, e) => AiPage(pack, done, start);
			busy = false;
			return;
		}
		Dictionary<string, object> info = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(f[3]);
		double ram = Convert.ToDouble(info["ram"]);
		bool low = ram < 15.5;
		Desk.Text(this, "AI 會用你自己寄出的信學你的語氣，把一般回覆草稿改寫得像你寫的。全部在這台電腦上執行，不連網、不上傳；語氣範例用你的 Windows 帳戶加密。", 70, 66, false);
		Desk.Text(this, "這台電腦：記憶體 " + ram + " GB，磁碟剩餘 " + info["free"] + " GB。", 138, 24, false);
		int y = 166;
		CheckBox ack = null;
		if (low)
		{
			Desk.Text(this, "記憶體低於 16 GB，仍可自行選擇啟用：每封回信可能要 30 秒以上，AI 寫信時 Outlook 和 Excel 偶爾會變慢；可用記憶體不到 " + info["minFree"] + " GB 時會自動改用範本。", y, 64, false).ForeColor = System.Drawing.Color.DarkRed;
			ack = Desk.Choice(this, "我了解，仍要啟用", y + 64, false);
			y += 98;
		}
		CheckBox consent = Desk.Choice(this, "同意讀取我的寄件備份（最近 " + info["months"] + " 個月、最多 " + string.Format("{0:N0}", info["scanMax"]) + " 封）來學語氣", y, false);
		Desk.Text(this, "你的名字", y + 36, 22, false);
		TextBox name = new TextBox();
		name.Left = 24; name.Top = y + 58; name.Width = 454;
		name.Text = Convert.ToString(info["name"]);
		Controls.Add(name);
		Desk.Text(this, "簽名檔從哪一行開始（可多個，用逗號分隔）", y + 92, 22, false);
		TextBox sig = new TextBox();
		sig.Left = 24; sig.Top = y + 114; sig.Width = 454;
		List<string> marks = new List<string>();
		object[] arr = info["markers"] as object[];
		if (arr != null) foreach (object o in arr) marks.Add(Convert.ToString(o));
		else if (info["markers"] is System.Collections.ArrayList) foreach (object o in (System.Collections.ArrayList)info["markers"]) marks.Add(Convert.ToString(o));
		sig.Text = string.Join(", ", marks.ToArray());
		Controls.Add(sig);
		Label status = Desk.Text(this, "", y + 146, 44, false);
		status.ForeColor = System.Drawing.Color.DarkBlue;
		ProgressBar bar = new ProgressBar();
		bar.Left = 24; bar.Top = y + 192; bar.Width = 454; bar.Height = 14;
		Controls.Add(bar);
		Button go = Desk.Btn(this, "啟用並建立語氣範例", 288, 473, 190);
		busy = false;
		go.Click += async (s, e) =>
		{
			if (low && !ack.Checked) { status.Text = "記憶體低於 16 GB：請先勾選「我了解，仍要啟用」。"; return; }
			if (!consent.Checked) { status.Text = "請先勾選同意讀取寄件備份。"; return; }
			if (name.Text.Trim().Length == 0) { status.Text = "請填你的名字。"; return; }
			busy = true;
			foreach (Control c in Controls) if (c != status && c != bar) c.Enabled = false;
			status.ForeColor = System.Drawing.Color.DarkBlue;
			status.Text = "準備中…";
			Dictionary<string, object> job = new Dictionary<string, object>();
			job["name"] = name.Text.Trim();
			job["markers"] = sig.Text.Split(new char[] { ',', '，' }, StringSplitOptions.RemoveEmptyEntries);
			job["pack"] = pack;
			job["lowRamAck"] = low;
			string jobPath = Path.Combine(target, "work\\ai-setup-job.json");
			File.WriteAllText(jobPath, new JavaScriptSerializer().Serialize(job), new System.Text.UTF8Encoding(false));
			string result;
			try
			{
				result = await Task.Run(() => RunTone("-Job \"" + jobPath + "\"", (text, v, m) => BeginInvoke((Action)(() =>
				{
					status.Text = text;
					if (m > 0) { bar.Maximum = m; bar.Value = Math.Min(v, m); }
				}))));
			}
			finally
			{
				try { File.Delete(jobPath); } catch { }
			}
			string[] g = result.Split(new char[] { '|' }, 4);
			string text4 = g.Length > 3 ? g[3] : result;
			if (g[0] == "DONE")
			{
				Finish(done + "\n\nAI 語氣回信已啟用，回覆草稿會用你的語氣寫。\n" + text4, start);
			}
			else
			{
				status.ForeColor = System.Drawing.Color.DarkRed;
				status.Text = "沒有啟用：" + text4;
				foreach (Control c in Controls) c.Enabled = true;
				busy = false;
			}
		};
	}

	private string AiLink()
	{
		try
		{
			Desk.Link(Environment.GetFolderPath(Environment.SpecialFolder.Programs), Path.Combine(target, "local_ai\\AI語氣回信設定.cmd"), "AI語氣回信設定.lnk", Path.Combine(target, "assets\\icons\\secretary.ico"));
			return "";
		}
		catch
		{
			return "\nAI語氣回信設定 捷徑未建立。";
		}
	}

	// -------------------------------------------

	// 已安裝時的更新畫面（同一個視窗，不另跳視窗）：選項、更新進度、AI 語氣設定、完成頁都在這裡。
	private bool updating;

	private bool ToneOn()
	{
		try { return File.ReadAllText(Path.Combine(target, "local_ai\\tone\\user.json")).Replace(" ", "").Contains("\"enabled\":true"); }
		catch { return false; }
	}

	// 已啟用 AI 語氣回信時：更新後用新版規則重新整理語氣範例，並顯示找了多少信。
	private async void RefreshTone(string done)
	{
		busy = true;
		Controls.Clear();
		Desk.Text(this, "重新整理語氣範例", 20, 45, true);
		Desk.Text(this, "程式已經更新好了。接著用新版的方式重新讀取你寄出的信，整理語氣範例，大約 20 秒到 1 分鐘。", 74, 60, false);
		Label status = Desk.Text(this, "準備中…", 150, 60, false);
		status.ForeColor = System.Drawing.Color.DarkBlue;
		ProgressBar bar = new ProgressBar();
		bar.Left = 24; bar.Top = 216; bar.Width = 454; bar.Height = 14;
		Controls.Add(bar);
		string res = await Task.Run(() => RunTone("-Rebuild", (text, v, m) => BeginInvoke((Action)(() =>
		{
			status.Text = text;
			if (m > 0) { bar.Maximum = m; bar.Value = Math.Min(v, m); }
		}))));
		string[] g = res.Split(new char[] { '|' }, 4);
		string text4 = g.Length > 3 ? g[3] : res;
		Finish(done + "\n\n" + (g[0] == "DONE" ? text4 : "語氣範例沒有重新整理（" + text4 + "），會沿用原本的範例，明天會自動再試。"), true);
	}

	private string InstalledVersion()
	{
		try
		{
			string v = FileVersionInfo.GetVersionInfo(ExeIn(target)).ProductVersion;
			return string.IsNullOrEmpty(v) || v.StartsWith("1.0") ? null : v;
		}
		catch { return null; }
	}

	// 比目前安裝的版本新的更新內容（取自內嵌的 changes.txt）。
	private static string Changes(string from)
	{
		List<string> lines = new List<string>();
		try
		{
			using (StreamReader r = new StreamReader(Assembly.GetExecutingAssembly().GetManifestResourceStream("changes"), System.Text.Encoding.UTF8))
			{
				string line;
				bool take = false;
				while ((line = r.ReadLine()) != null)
				{
					if (line.StartsWith("#") && !line.StartsWith("##")) continue;
					if (line.StartsWith("## "))
					{
						string v = line.Substring(3).Trim();
						take = from == null ? lines.Count == 0 : Newer(v, from);
						continue;
					}
					if (take && line.Trim().Length > 0 && lines.Count < 5) lines.Add("・" + line.Trim());
				}
			}
		}
		catch { }
		return lines.Count > 0 ? string.Join("\n", lines.ToArray()) : "・程式修正與改善。";
	}

	private static bool Newer(string a, string b)
	{
		try { return new Version(Pad(a)) > new Version(Pad(b)); } catch { return true; }
	}

	private static string Pad(string v)
	{
		string[] p = v.Split('-')[0].Split('.');
		List<string> q = new List<string>(p);
		while (q.Count < 3) q.Add("0");
		return string.Join(".", q.ToArray());
	}

	private void UpdatePage(string error)
	{
		updating = true;
		Controls.Clear();
		Desk.Text(this, "更新 Outlook AI 秘書", 20, 45, true);
		string from = InstalledVersion();
		Desk.Text(this, (from != null ? "目前版本 " + from + "，" : "") + "更新到版本 " + Ver.Version + "。帳戶、設定、紀錄和學習資料都會保留。\n更新時會自動結束正在執行的秘書，更新完成後再重新開啟。", 70, 66, false);
		Label head = Desk.Text(this, "本次更新內容", 140, 24, false);
		head.Font = new System.Drawing.Font(head.Font, System.Drawing.FontStyle.Bold);
		Desk.Text(this, Changes(from), 166, 90, false);
		bool tracking0 = false;
		try
		{
			Dictionary<string, object> st = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(File.ReadAllText(Data(target, "app\\core\\settings.json")));
			tracking0 = st.ContainsKey("caseTracking") && object.Equals(st["caseTracking"], true);
		}
		catch { }
		CheckBox track = Desk.Choice(this, "啟用案件追蹤、提醒及主管早報（比對本人寄件、在本機學習）", 262, tracking0);
		Controls.Add(track);
		string pack = FindPack();
		bool hasAi = File.Exists(Path.Combine(target, "local_ai\\tone\\user.json"));
		CheckBox setAi = null;
		if (!hasAi && (pack != null || PackInstalled()))
		{
			string[] hw = Hardware(RamGB());
			setAi = Desk.Choice(this, "更新後設定 AI 語氣回信", 294, hw[0] == "ok");
			Controls.Add(setAi);
			if (hw[0] == "no") setAi.Enabled = false;
			Label v = Desk.Text(this, hw[2], 324, 76, false);
			v.ForeColor = hw[0] == "ok" ? System.Drawing.Color.DarkGreen : hw[0] == "slow" ? System.Drawing.Color.DarkOrange : System.Drawing.Color.DarkRed;
		}
		if (error != null)
		{
			Label e = Desk.Text(this, "未能完成更新：" + error, 404, 64, false);
			e.ForeColor = System.Drawing.Color.DarkRed;
		}
		back = Desk.Btn(this, "不更新，開啟秘書", 24, 473, 190);
		back.Click += (s, e) => { try { Process.Start(ExeIn(target)); } catch { } Close(); };
		next = Desk.Btn(this, error == null ? "更新" : "重試", 315, 473, 153);
		next.Click += (s, e) => Repair(track.Checked, setAi != null && setAi.Checked && setAi.Enabled, pack);
	}

	private async void Repair(bool enabled, bool wantAi, string pack)
	{
		busy = true;
		foreach (Control c in Controls) c.Enabled = false;
		next.Text = "更新中…";
		try
		{
			await Task.Run(() => Upgrade(target, enabled));
			Register();
			RenameLinks();
			next.Text = "核對信箱中…";
			string notes = await CheckFolder();
			if (pack != null || PackInstalled()) notes += AiLink();
			RememberPack(pack);
			string done = "Outlook AI 秘書已更新到版本 " + Ver.Version + "，帳戶與紀錄都保留。" + notes + "\n按「關閉並啟動秘書」就會重新開始監控。";
			if (wantAi)
			{
				AiPage(pack, done, true);
				return;
			}
			if (ToneOn())
			{
				RefreshTone(done);
				return;
			}
			Finish(done, true);
		}
		catch (Exception ex)
		{
			busy = false;
			UpdatePage(ex.Message);
		}
	}

	private static string B(bool b)
	{
		return b ? "true" : "false";
	}

	public static void Unpack(string path, string settings)
	{
		if (Directory.Exists(path) || File.Exists(path))
		{
			throw new Exception("安裝位置已存在，已保留原資料。");
		}
		string tmp = path + ".i-" + Guid.NewGuid().ToString("N").Substring(0, 8);
		string prefix = Path.GetFullPath(tmp) + Path.DirectorySeparatorChar;
		Directory.CreateDirectory(tmp);
		using (Stream stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("team.zip"))
		using (ZipArchive zip = new ZipArchive(stream, ZipArchiveMode.Read))
		{
			foreach (ZipArchiveEntry entry in zip.Entries)
			{
				string full = Path.GetFullPath(Path.Combine(tmp, entry.FullName));
				if (!full.StartsWith(prefix, StringComparison.OrdinalIgnoreCase) || entry.FullName.Contains(":"))
				{
					throw new Exception("路徑核對失敗");
				}
				Directory.CreateDirectory(Path.GetDirectoryName(full));
				if (entry.Name.Length > 0)
				{
					entry.ExtractToFile(full);
				}
			}
		}
		Directory.CreateDirectory(Path.Combine(tmp, "work"));
		Directory.CreateDirectory(Path.Combine(tmp, "app\\jobs\\queue"));
		File.WriteAllText(Path.Combine(tmp, "app\\core\\settings.json"), settings);
		AddTools(tmp);
		Directory.Move(tmp, path);
	}

	// 升級後捷徑指到新的主程式：舊名「Outlook AI 秘書 RUN_5」或指向舊 RUN_5.exe 的捷徑換掉（桌面原本沒有就不新建）。
	private void RenameLinks()
	{
		string oldExe = Path.Combine(target, OldExeName);
		foreach (Environment.SpecialFolder sf in new Environment.SpecialFolder[] { Environment.SpecialFolder.Programs, Environment.SpecialFolder.DesktopDirectory })
		{
			try
			{
				string dir = Environment.GetFolderPath(sf);
				bool had = false;
				foreach (string n in new string[] { "Outlook AI 秘書 RUN_5.lnk", "Outlook AI 秘書.lnk" })
				{
					string l = Path.Combine(dir, n);
					if (!File.Exists(l)) continue;
					dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell", true));
					string to = (string)shell.CreateShortcut(l).TargetPath;
					if (string.Equals(to, oldExe, StringComparison.OrdinalIgnoreCase) || string.Equals(to, AppPath(), StringComparison.OrdinalIgnoreCase))
					{
						File.Delete(l);
						had = true;
					}
				}
				if (had || sf == Environment.SpecialFolder.Programs) Desk.Link(dir, AppPath());
			}
			catch { }
		}
		// 登入時自動啟動：原本指向舊 RUN_5.exe 的設定改指新主程式
		try
		{
			using (RegistryKey k = Registry.CurrentUser.CreateSubKey(Desk.Key))
			{
				string v = k.GetValue(Desk.Name) as string;
				if (string.Equals(v, Desk.Command(oldExe), StringComparison.OrdinalIgnoreCase)) k.SetValue(Desk.Name, Desk.Command(AppPath()));
			}
		}
		catch { }
		GuideLink();
	}

	// 開始功能表的「Outlook AI 秘書 使用說明」
	private string GuideLink()
	{
		try
		{
			Desk.Link(Environment.GetFolderPath(Environment.SpecialFolder.Programs), Path.Combine(target, "使用說明.html"), "Outlook AI 秘書 使用說明.lnk", Path.Combine(target, "assets\\icons\\secretary.ico"));
			return "";
		}
		catch { return "\n使用說明捷徑未建立。"; }
	}

	// ---------- 1.4 起的資料夾結構：主程式改名、程式放在 app\<功能> ----------
	public const string ExeName = "OutlookAISecretary.exe";
	public const string OldExeName = "RUN_5.exe";
	// 新位置 ← 1.3.3 以前的位置
	public static readonly string[][] OldLayout = {
		new string[] { "app\\engine", "phase2b" }, new string[] { "app\\habits", "phase3" }, new string[] { "app\\decide", "phase4" },
		new string[] { "app\\core", "phase5" }, new string[] { "app\\rfq", "phase6a" }, new string[] { "app\\attachments", "phase6b" },
		new string[] { "app\\ocr", "phase6c" }, new string[] { "app\\jobs", "phase6d" }, new string[] { "app\\drafts", "phase6e" },
		new string[] { "app\\archive", "phase6f" }, new string[] { "app\\drawings", "phase6g" }, new string[] { "app\\review", "phase6h" },
		new string[] { "app\\digest", "phase6i" }, new string[] { "app\\cases", "phase7a" }, new string[] { "app\\analysis", "phase7b" },
		new string[] { "app\\coverage", "phase7c" }, new string[] { "app\\planner", "phase7d" }, new string[] { "app\\reminders", "phase7e" },
		new string[] { "app\\briefing", "phase7f" }
	};

	// 安裝資料夾裡的主程式（新名或舊名）；都沒有就是 null。
	public static string ExeIn(string root)
	{
		foreach (string n in new string[] { ExeName, OldExeName })
		{
			string p = Path.Combine(root, n);
			if (File.Exists(p)) return p;
		}
		return null;
	}

	private static Process[] Running()
	{
		List<Process> list = new List<Process>(Process.GetProcessesByName("OutlookAISecretary"));
		list.AddRange(Process.GetProcessesByName("RUN_5"));
		return list.ToArray();
	}

	// 新位置的檔案；舊版安裝（還沒搬）就回傳舊位置。
	public static string Data(string root, string rel)
	{
		string p = Path.Combine(root, rel);
		if (File.Exists(p) || Directory.Exists(p)) return p;
		foreach (string[] m in OldLayout)
		{
			if (rel.Equals(m[0], StringComparison.OrdinalIgnoreCase) || rel.StartsWith(m[0] + "\\", StringComparison.OrdinalIgnoreCase))
			{
				string old = Path.Combine(root, m[1] + rel.Substring(m[0].Length));
				if (File.Exists(old) || Directory.Exists(old)) return old;
			}
		}
		return p;
	}

	// 舊版資料搬到新位置：phase 資料夾裡的個人資料移到 app\<功能>，舊的程式檔與舊主程式不留。
	public static void Migrate(string root)
	{
		foreach (string[] m in OldLayout)
		{
			string from = Path.Combine(root, m[1]);
			if (!Directory.Exists(from)) continue;
			Safe(from);
			MoveInto(from, Path.Combine(root, m[0]));
			DeleteTree(from);
		}
		foreach (string n in new string[] { OldExeName, "run_5.cmd", "matching_2d.py", "rules_2d.json", "使用說明.txt", "使用說明-AI語氣回信.txt" })
		{
			string f = Path.Combine(root, n);
			if (File.Exists(f)) File.Delete(f);
		}
	}

	private static void MoveInto(string from, string to)
	{
		Directory.CreateDirectory(to);
		foreach (string f in Directory.GetFiles(from))
		{
			Safe(f);
			string name = Path.GetFileName(f), dest = Path.Combine(to, name);
			if (name.EndsWith(".py") || name.EndsWith(".ps1") || name.EndsWith(".pyc")) continue;
			if (!File.Exists(dest) || name == "local.json" || name == "calendar.json") File.Copy(f, dest, true);
		}
		foreach (string d in Directory.GetDirectories(from))
		{
			Safe(d);
			if (Path.GetFileName(d) == "__pycache__") continue;
			MoveInto(d, Path.Combine(to, Path.GetFileName(d)));
		}
	}

	private string AppPath()
	{
		return Path.Combine(target, ExeName);
	}

	private void Page(int n)
	{
		step = n;
		Controls.Clear();
		switch (n)
		{
		case 0:
			Desk.Text(this, "1 / 4   Outlook AI 秘書", 18, 48, true);
			Desk.Text(this, Features, 76, 124, false);
			Desk.Text(this, "限 Windows x64 及已登入的 Classic Outlook。僅安裝於目前使用者帳戶，無需管理員權限。", 208, 62, false);
			Desk.Text(this, "讀取預設信箱的新信與附件，在本機分析並建立草稿。請遵守公司規定，核對收件人及附件後自行寄出。", 275, 68, false);
			where = Desk.Text(this, "安裝位置\n" + target + (Restoring() ? "\n（沿用上次保留的設定和學習資料）" : ""), 348, 63, false);
			where.Width = 340;
			Button change = Desk.Btn(this, "變更位置…", 372, 352, 106);
			change.Click += (s, e) => PickTarget();
			Controls.Add(agree);
			next = Desk.Btn(this, "下一步", 315, 473, 153);
			next.Enabled = agree.Checked;
			next.Click += (s, e) => Page(1);
			break;
		case 1:
			Desk.Text(this, "2 / 4   選擇監控範圍", 20, 45, true);
			Desk.Text(this, "預設只監控收件匣新信。勾選「案件追蹤」會一併啟用本人寄件比對，資料僅在本機分析。", 74, 60, false);
			foreach (CheckBox c in new CheckBox[] { all, labels, learning, tracking, history, aut, desktop, launch }) Controls.Add(c);
			Desk.Text(this, "安裝時會建立或沿用「AI秘書」。選用追蹤另建「AI秘書早報」。", 408, 59, false);
			back = Desk.Btn(this, "上一步", 24, 473, 117);
			back.Click += (s, e) => Page(0);
			next = Desk.Btn(this, "下一步", 315, 473, 153);
			next.Click += (s, e) => Page(2);
			break;
		case 2:
		{
			Desk.Text(this, "3 / 4   AI 語氣回信（選用）", 20, 45, true);
			Desk.Text(this, "AI 會用你自己寄出的信學你的語氣，把一般回覆草稿改寫得像你寫的。全部在這台電腦上執行，不連網、不上傳；草稿一樣由你核對後手動寄出。", 74, 84, false);
			string pack = FindPack();
			double ram = RamGB();
			Controls.Add(ai);
			if (pack == null)
			{
				ai.Checked = false;
				ai.Enabled = false;
				Desk.Text(this, "安裝檔旁邊沒有「" + PackName + "」資料夾（約 4.7 GB）。如果它放在別的地方，按「選擇資料夾…」指給我。不裝也可以正常使用，回覆草稿用原本的範本；之後可從開始功能表的「AI語氣回信設定」再設定。", 200, 110, false);
				Button pick = Desk.Btn(this, "選擇資料夾…", 24, 318, 160);
				pick.Click += (s, e) =>
				{
					using (FolderBrowserDialog d = new FolderBrowserDialog())
					{
						d.Description = "選擇「" + PackName + "」資料夾（裡面有 SHA256SUMS.txt）";
						if (d.ShowDialog(this) != DialogResult.OK) return;
						if (!File.Exists(Path.Combine(d.SelectedPath, "SHA256SUMS.txt")))
						{
							MessageBox.Show("這個資料夾不是 AI Model（裡面沒有 SHA256SUMS.txt）。", "AI 語氣回信", MessageBoxButtons.OK, MessageBoxIcon.Warning);
							return;
						}
						pickedPack = d.SelectedPath;
						ai.Checked = true;
						Page(2);
					}
				};
			}
			else
			{
				Desk.Text(this, "已找到 AI 模型：" + pack, 198, 44, false);
				string[] hw = Hardware(ram);
				Desk.Text(this, hw[1], 246, 92, false);
				Label v = Desk.Text(this, hw[2], 342, 120, false);
				v.ForeColor = hw[0] == "ok" ? System.Drawing.Color.DarkGreen : hw[0] == "slow" ? System.Drawing.Color.DarkOrange : System.Drawing.Color.DarkRed;
				if (hw[0] == "no") { ai.Checked = false; ai.Enabled = false; }
				else
				{
					ai.Enabled = true;
					if (!hwDefaulted) { ai.Checked = hw[0] == "ok"; hwDefaulted = true; }
				}
			}
			back = Desk.Btn(this, "上一步", 24, 473, 117);
			back.Click += (s, e) => Page(1);
			next = Desk.Btn(this, "下一步", 315, 473, 153);
			next.Click += (s, e) => Install();
			break;
		}
		}
	}

	private async void Install()
	{
		if (busy) return;
		if (!Environment.Is64BitOperatingSystem || Type.GetTypeFromProgID("Outlook.Application") == null)
		{
			MessageBox.Show("未偵測到傳統版 Outlook。請先確認 Classic Outlook 已安裝，再重新執行。");
			return;
		}
		bool restore = Restoring();
		if (Directory.Exists(target) && !restore)
		{
			MessageBox.Show("安裝位置已存在，不會覆蓋現有設定。請按「變更位置…」換一個位置。");
			return;
		}
		if (!string.Equals(target, DefaultTarget, StringComparison.OrdinalIgnoreCase))
		{
			string err = CheckTarget(Path.GetDirectoryName(target));
			if (err != null)
			{
				MessageBox.Show(err);
				return;
			}
		}
		// 先記下是否要設定 AI，再把畫面鎖住（鎖住後勾選框會變成停用）。
		string pack = FindPack();
		bool wantAi = ai.Checked && ai.Enabled && pack != null;
		busy = true;
		foreach (Control c in Controls) c.Enabled = false;
		next.Text = "安裝中…";
		string cfg = "{\"teamMode\":true,\"store\":\"\",\"routes\":{},\"labels\":" + B(labels.Checked) + ",\"caseTracking\":" + B(tracking.Checked) + ",\"learning\":" + B(learning.Checked) + ",\"history\":" + B(history.Checked) + ",\"allFolders\":" + B(all.Checked) + "}";
		try
		{
			if (restore) await Task.Run(() => Restore(target, cfg));
			else await Task.Run(() => Unpack(target, cfg));
			Register();
			next.Text = "核對信箱中…";
			string notes = await CheckFolder();
			try { Desk.Link(Environment.GetFolderPath(Environment.SpecialFolder.Programs), AppPath()); }
			catch { notes += "\n開始選單捷徑未建立。"; }
			if (desktop.Checked)
			{
				try { Desk.Link(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), AppPath()); }
				catch { notes += "\n桌面捷徑未建立。"; }
			}
			if (aut.Checked)
			{
				try { Desk.Auto(AppPath(), true); }
				catch { notes += "\n登入時啟動未設定。"; }
			}
			if (pack != null) notes += AiLink();
			notes += GuideLink();
			RememberPack(pack);
			string done = "Outlook AI 秘書安裝完成。請從桌面或開始功能表的「Outlook AI 秘書」開啟，關閉視窗後仍會在通知區域執行。\n" + target + notes;
			if (wantAi)
			{
				AiPage(pack, done, launch.Checked);
				return;
			}
			Finish(done, launch.Checked);
		}
		catch (Exception ex)
		{
			MessageBox.Show("請檢查安裝位置、磁碟空間及公司執行原則。\n" + ex.Message);
			busy = false;
			Close();
		}
	}

	public Setup()
	{
		Desk.Style(this, "Outlook AI 秘書 安裝（版本 " + Ver.Version + "）", 535);
		agree = Desk.Choice(this, "我同意建立 AI秘書 資料夾、郵件摘要及草稿", 418, false);
		agree.CheckedChanged += (s, e) => { if (step == 0) next.Enabled = agree.Checked; };
		all = Desk.Choice(this, "一併監控預設信箱的其他業務資料夾", 134, false);
		labels = Desk.Choice(this, "允許在原信加上業務分類標籤", 170, false);
		learning = Desk.Choice(this, "比對本人寄件備份與草稿，在本機學習寫信習慣", 206, false);
		tracking = Desk.Choice(this, "案件追蹤、提醒及 AI秘書早報（含寄件比對）", 240, false);
		tracking.CheckedChanged += (s, e) => { if (tracking.Checked) learning.Checked = true; };
		learning.CheckedChanged += (s, e) => { if (!learning.Checked) tracking.Checked = false; };
		history = Desk.Choice(this, "唯讀回查監控範圍近一年的詢價及附件", 274, false);
		aut = Desk.Choice(this, "登入 Windows 後自動啟動並縮至通知區域", 306, false);
		desktop = Desk.Choice(this, "建立桌面捷徑", 338, true);
		launch = Desk.Choice(this, "完成後立即啟動監控", 370, true);
		ai = Desk.Choice(this, "安裝時一併設定 AI 語氣回信", 166, true);
		FormClosing += (s, a) => { if (busy) a.Cancel = true; };
		Page(0);
	}

	[STAThread]
	private static void Main()
	{
		Application.EnableVisualStyles();
		Application.SetCompatibleTextRenderingDefault(false);
		Setup f = new Setup();
		if (ExeIn(f.target) != null)
		{
			f.UpdatePage(null);
			Application.Run(f);
		}
		else
		{
			Application.Run(f);
		}
	}
}

// 讀其他程式目前的工作資料夾（例如別的軟體把工作資料夾設在安裝資料夾裡，Windows 就不讓更新換掉資料夾）。只讀，不改任何東西。
internal static class ProcCwd
{
	[System.Runtime.InteropServices.StructLayout(System.Runtime.InteropServices.LayoutKind.Sequential)]
	private struct Basic { public IntPtr Exit; public IntPtr Peb; public IntPtr Affinity; public IntPtr Priority; public IntPtr Id; public IntPtr Parent; }
	[System.Runtime.InteropServices.DllImport("ntdll.dll")]
	private static extern int NtQueryInformationProcess(IntPtr h, int c, ref Basic i, int l, out int r);
	[System.Runtime.InteropServices.DllImport("kernel32.dll")]
	private static extern IntPtr OpenProcess(int access, bool inherit, int pid);
	[System.Runtime.InteropServices.DllImport("kernel32.dll")]
	private static extern bool ReadProcessMemory(IntPtr h, IntPtr a, byte[] b, int n, out IntPtr r);
	[System.Runtime.InteropServices.DllImport("kernel32.dll")]
	private static extern bool CloseHandle(IntPtr h);

	public static int Parent(int pid)
	{
		IntPtr h = OpenProcess(0x0400 | 0x1000, false, pid);
		if (h == IntPtr.Zero) h = OpenProcess(0x1000, false, pid);
		if (h == IntPtr.Zero) return 0;
		try
		{
			Basic b = new Basic();
			int r;
			if (NtQueryInformationProcess(h, 0, ref b, System.Runtime.InteropServices.Marshal.SizeOf(b), out r) != 0) return 0;
			return (int)(long)b.Parent;
		}
		catch { return 0; }
		finally { CloseHandle(h); }
	}

	public static string Get(int pid)
	{
		if (IntPtr.Size != 8) return null;
		IntPtr h = OpenProcess(0x0410, false, pid);
		if (h == IntPtr.Zero) return null;
		try
		{
			Basic b = new Basic();
			int r;
			if (NtQueryInformationProcess(h, 0, ref b, System.Runtime.InteropServices.Marshal.SizeOf(b), out r) != 0 || b.Peb == IntPtr.Zero) return null;
			byte[] p = new byte[8];
			IntPtr n;
			if (!ReadProcessMemory(h, b.Peb + 0x20, p, 8, out n)) return null;
			IntPtr pp = (IntPtr)BitConverter.ToInt64(p, 0);
			byte[] u = new byte[16];
			if (!ReadProcessMemory(h, pp + 0x38, u, 16, out n)) return null;
			int len = BitConverter.ToUInt16(u, 0);
			if (len == 0 || len > 4096) return null;
			byte[] s = new byte[len];
			if (!ReadProcessMemory(h, (IntPtr)BitConverter.ToInt64(u, 8), s, len, out n)) return null;
			return System.Text.Encoding.Unicode.GetString(s);
		}
		catch { return null; }
		finally { CloseHandle(h); }
	}
}
