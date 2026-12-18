// OutlookAISecretary.exe（舊名 RUN_5.exe）：通知區域的信封與監控視窗。由 1.2 版反編譯還原，版本字樣改由 installer\build.ps1 產生的 RunVer.cs 提供。
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;

internal class Tray : ApplicationContext
{
	private readonly string root = Desk.Root;

	private readonly string exe = Application.ExecutablePath;

	private readonly NotifyIcon icon = new NotifyIcon();

	private readonly Form f = new Form();

	private readonly System.Windows.Forms.Timer tick = new System.Windows.Forms.Timer();

	private readonly ToolStripMenuItem auto = new ToolStripMenuItem("登入時自動啟動");

	private readonly ToolStripMenuItem pause = new ToolStripMenuItem("暫停監控");

	private readonly ToolStripMenuItem state = new ToolStripMenuItem("準備中");

	private readonly EventWaitHandle show;

	private CheckBox box;

	private Label status;

	private Button toggle;

	private Process proc;

	private string stop;

	private bool stopping;

	// 回覆規則：秘書建議已經提醒過的寄件人（每次開機只提醒一次）；最後一個氣球提示是不是回覆規則的建議
	private readonly HashSet<string> told = new HashSet<string>();

	private bool ruleBalloon;

	private int ruleTicks;

	private bool brokenTold;

	private bool quitting;

	private bool sync;

	private DateTime launched;

	[DllImport("user32.dll")]
	private static extern bool DestroyIcon(IntPtr h);

	private static Icon Mail()
	{
		using (Bitmap bitmap = new Bitmap(32, 32))
		{
		using (Graphics graphics = Graphics.FromImage(bitmap))
		{
		graphics.Clear(Color.Transparent);
		graphics.FillEllipse(Brushes.Teal, 0, 0, 32, 32);
		graphics.FillRectangle(Brushes.White, 5, 9, 22, 15);
		using (Pen pen = new Pen(Color.Teal, 2f))
		{
			graphics.DrawLines(pen, new Point[3]
			{
				new Point(5, 10),
				new Point(16, 18),
				new Point(27, 10)
			});
		}
		IntPtr hicon = bitmap.GetHicon();
		try
		{
			return (Icon)Icon.FromHandle(hicon).Clone();
		}
		finally
		{
			DestroyIcon(hicon);
		}
		}
		}
	}

	private string Worker()
	{
		string text = Path.Combine(root, "runtime\\pwsh\\pwsh.exe");
		if (File.Exists(text))
		{
			return text;
		}
		return text;
	}

	private void Display()
	{
		f.Show();
		f.WindowState = FormWindowState.Normal;
		f.Activate();
	}

	private void SyncAuto(bool? desired)
	{
		sync = true;
		try
		{
			ToolStripMenuItem toolStripMenuItem = auto;
			bool flag = (box.Checked = Desk.Auto(exe, desired));
			toolStripMenuItem.Checked = flag;
		}
		catch (Exception ex)
		{
			box.Checked = auto.Checked;
			MessageBox.Show("登入設定未變更。\n" + ex.Message);
		}
		finally
		{
			sync = false;
		}
	}

	private void Set(string text)
	{
		status.Text = text;
		string text2 = text.Split('\n', '｜')[0].Trim();
		if (text2.Length > 40)
		{
			text2 = text2.Substring(0, 40);
		}
		icon.Text = "Outlook AI 秘書 · " + text2;
		state.Text = text2;
		Button button = toggle;
		bool enabled = (pause.Enabled = !stopping && !quitting);
		button.Enabled = enabled;
		Button button2 = toggle;
		string text3 = (pause.Text = ((proc == null) ? "啟動監控" : "暫停監控"));
		button2.Text = text3;
	}

	private void Start()
	{
		if (proc != null || quitting)
		{
			return;
		}
		try
		{
			string text = Guid.NewGuid().ToString("N");
			stop = Path.Combine(root, "work\\stop-" + text);
			Directory.CreateDirectory(Path.Combine(root, "work"));
			if (!File.Exists(Worker()))
			{
				throw new Exception("缺少執行環境");
			}
			ProcessStartInfo processStartInfo = new ProcessStartInfo(Worker(), "-NoLogo -NoProfile -NonInteractive -STA -File \"" + Path.Combine(root, "app\\core\\start.ps1") + "\" -TrayId " + text + " -Owner " + Process.GetCurrentProcess().Id);
			processStartInfo.WorkingDirectory = root;
			processStartInfo.UseShellExecute = false;
			processStartInfo.CreateNoWindow = true;
			processStartInfo.WindowStyle = ProcessWindowStyle.Hidden;
			processStartInfo.EnvironmentVariables["POWERSHELL_TELEMETRY_OPTOUT"] = "1";
			processStartInfo.EnvironmentVariables["POWERSHELL_UPDATECHECK"] = "Off";
			launched = DateTime.UtcNow;
			proc = Process.Start(processStartInfo);
			Set("啟動中，等待 Classic Outlook 回報。");
		}
		catch (Exception ex)
		{
			Set("未啟動。" + ex.Message);
			Display();
		}
	}

	private void Stop(bool exit)
	{
		quitting = quitting || exit;
		if (proc == null)
		{
			if (quitting)
			{
				ExitThread();
			}
			return;
		}
		try
		{
			File.WriteAllText(stop, "stop");
			stopping = true;
			Set("正在結束本輪工作，請稍候…");
		}
		catch
		{
			quitting = false;
			Set("無法建立停止通知，請確認專案資料夾可寫入。");
			Display();
		}
	}

	private void Toggle()
	{
		if (proc == null)
		{
			Start();
		}
		else
		{
			Stop(exit: false);
		}
	}

	private string Health()
	{
		string path = Path.Combine(root, "app\\core\\tray-status.txt");
		if (!File.Exists(path) || File.GetLastWriteTimeUtc(path) < launched.AddSeconds(-1.0))
		{
			return "";
		}
		return File.ReadAllText(path);
	}

	// 每分鐘看一次背景監控有沒有新的「之後不擬」建議，有就用氣球提示，點了打開回覆規則
	private void RuleHint()
	{
		if (++ruleTicks % 60 != 5) return;
		try
		{
			if (!brokenTold && Rules.Broken(root))
			{
				brokenTold = true;
				ruleBalloon = true;
				icon.ShowBalloonTip(10000, "Outlook AI 秘書 回覆規則", "回覆規則檔讀不到，目前照預設判斷。點這裡打開回覆規則重新儲存。", ToolTipIcon.Warning);
				return;
			}
			foreach (KeyValuePair<string, int> s in Rules.Suggestions(root))
			{
				if (!told.Add(s.Key)) continue;
				ruleBalloon = true;
				icon.ShowBalloonTip(10000, "Outlook AI 秘書 回覆規則", "你最近刪掉了 " + s.Value + " 封「" + s.Key + "」的回覆草稿。點這裡決定之後要不要略過這個寄件人。", ToolTipIcon.Info);
				return;
			}
		}
		catch { }
	}

	private void Refresh()
	{
		RuleHint();
		if (show.WaitOne(0))
		{
			Display();
		}
		if (proc == null)
		{
			return;
		}
		if (proc.HasExited)
		{
			int exitCode = proc.ExitCode;
			proc.Dispose();
			proc = null;
			try
			{
				if (File.Exists(stop))
				{
					File.Delete(stop);
				}
			}
			catch
			{
			}
			if (quitting)
			{
				ExitThread();
				return;
			}
			bool flag = stopping;
			stopping = false;
			string text = "監控已停止，請檢查 Outlook 登入狀態與公司執行原則。";
			try
			{
				if (Health().StartsWith("無法") || Health().StartsWith("帳戶"))
				{
					text = Health();
				}
			}
			catch
			{
			}
			string text2;
			if (flag)
			{
				text2 = "監控已暫停。可按「啟動監控」恢復。";
			}
			else
			{
				text2 = ((exitCode == 2) ? "秘書已經在執行中。請先在原視窗按 Q，再按啟動監控。" : text);
			}
			Set(text2);
			if (!flag)
			{
				ruleBalloon = false;
				icon.ShowBalloonTip(6000, "Outlook AI 秘書", state.Text, ToolTipIcon.Warning);
				Display();
			}
		}
		else
		{
			if (stopping)
			{
				return;
			}
			try
			{
				string text3 = Health();
				if (text3.Length > 0)
				{
					Set(text3);
				}
			}
			catch (IOException)
			{
			}
			catch (UnauthorizedAccessException)
			{
			}
		}
	}

	public Tray(bool login, EventWaitHandle e)
	{
		show = e;
		Desk.Style(f, "Outlook AI 秘書", 338);
		Desk.Text(f, "郵件監控", 22, 36, big: true).Width = 292;
		Label label = Desk.Text(f, "版本 " + RunVer.Version, 21, 33, big: false);
		label.Left = 354;
		label.Width = 119;
		label.TextAlign = ContentAlignment.MiddleCenter;
		label.BackColor = Color.FromArgb(222, 244, 241);
		label.ForeColor = Color.FromArgb(0, 98, 96);
		label.BringToFront();
		status = Desk.Text(f, "啟動中", 72, 93, big: false);
		box = Desk.Choice(f, "登入 Windows 後自動啟動，縮至通知區域", 171, val: false);
		Desk.Text(f, "按 × 或最小化會留在通知區域。右鍵點信封可結束程式。", 212, 48, big: false);
		toggle = Desk.Btn(f, "暫停監控", 24, 272, 148);
		Button button = toggle;
		EventHandler value = (object param0, EventArgs param1) =>
		{
			Toggle();
		};
		button.Click += value;
		Desk.Btn(f, "縮至通知區域", 288, 272, 185).Click += (object param0, EventArgs param1) =>
		{
			f.Hide();
		};
		ContextMenuStrip contextMenuStrip = new ContextMenuStrip();
		state.Enabled = false;
		contextMenuStrip.Items.Add(state);
		contextMenuStrip.Items.Add("開啟控制視窗", null, (object param0, EventArgs param1) =>
		{
			Display();
		});
		contextMenuStrip.Items.Add("使用說明", null, (object param0, EventArgs param1) =>
		{
			string guide = Path.Combine(root, "使用說明.html");
			if (File.Exists(guide)) Process.Start(guide);
			else MessageBox.Show("找不到使用說明檔。", "Outlook AI 秘書");
		});
		contextMenuStrip.Items.Add("回覆規則…", null, (object param0, EventArgs param1) =>
		{
			Rules.Show(root);
		});
		icon.BalloonTipClicked += (object param0, EventArgs param1) =>
		{
			if (ruleBalloon) Rules.Show(root);
		};
		contextMenuStrip.Items.Add(pause);
		pause.Click += (object param0, EventArgs param1) =>
		{
			Toggle();
		};
		contextMenuStrip.Items.Add(auto);
		auto.Click += (object param0, EventArgs param1) =>
		{
			SyncAuto(!auto.Checked);
		};
		contextMenuStrip.Items.Add(new ToolStripSeparator());
		contextMenuStrip.Items.Add("結束 Outlook AI 秘書", null, (object param0, EventArgs param1) =>
		{
			Stop(exit: true);
		});
		box.CheckedChanged += (object param0, EventArgs param1) =>
		{
			if (!sync)
			{
				SyncAuto(box.Checked);
			}
		};
		f.Resize += (object param0, EventArgs param1) =>
		{
			if (f.WindowState == FormWindowState.Minimized)
			{
				f.Hide();
			}
		};
		f.FormClosing += (object s, FormClosingEventArgs a) =>
		{
			if (a.CloseReason == CloseReason.UserClosing && !quitting)
			{
				a.Cancel = true;
				f.Hide();
			}
		};
		icon.Icon = Mail();
		f.Icon = icon.Icon;
		icon.ContextMenuStrip = contextMenuStrip;
		icon.DoubleClick += (object param0, EventArgs param1) =>
		{
			Display();
		};
		icon.Visible = true;
		SyncAuto(null);
		if (!login)
		{
			Display();
		}
		Start();
		tick.Interval = 1000;
		tick.Tick += (object param0, EventArgs param1) =>
		{
			Refresh();
		};
		tick.Start();
	}

	protected override void ExitThreadCore()
	{
		tick.Stop();
		icon.Visible = false;
		icon.Dispose();
		f.Dispose();
		base.ExitThreadCore();
	}

	[STAThread]
	private static void Main(string[] args)
	{
		Application.EnableVisualStyles();
		Application.SetCompatibleTextRenderingDefault(defaultValue: false);
		using (Mutex mutex = new Mutex(false, "Local\\OutlookAIManager.Tray5"))
		{
		using (EventWaitHandle eventWaitHandle = new EventWaitHandle(false, EventResetMode.AutoReset, "Local\\OutlookAIManager.Show5"))
		{
		try
		{
			if (!mutex.WaitOne(0))
			{
				eventWaitHandle.Set();
				return;
			}
		}
		catch (AbandonedMutexException)
		{
		}
		try
		{
			Application.Run(new Tray(Array.IndexOf(args, "/login") >= 0, eventWaitHandle));
		}
		finally
		{
			mutex.ReleaseMutex();
		}
		}
		}
	}
}
