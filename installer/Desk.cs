using System;
using System.Drawing;
using System.IO;
using System.Windows.Forms;
using Microsoft.Win32;

// 安裝程式共用的畫面與捷徑工具（由 1.2 安裝程式還原，1.3 起原始碼放在這裡）。
internal static class Desk
{
	public static string Key = "Software\\Microsoft\\Windows\\CurrentVersion\\Run";

	public static string Name = "OutlookAIManager.Run5";

	public static string Command(string file)
	{
		return "\"" + file + "\" /login";
	}

	public static bool Auto(string exe, bool? value)
	{
		using (RegistryKey registryKey = Registry.CurrentUser.CreateSubKey(Key))
		{
			string text = registryKey.GetValue(Name) as string;
			bool flag = string.Equals(text, Command(exe), StringComparison.OrdinalIgnoreCase);
			if (value == true && !flag)
			{
				if (text != null)
				{
					throw new Exception("已有另一個安裝位置的登入啟動設定。請先在原版取消勾選。");
				}
				registryKey.SetValue(Name, Command(exe));
				return true;
			}
			if (value == false && flag)
			{
				registryKey.DeleteValue(Name, false);
				return false;
			}
			return flag;
		}
	}

	public static void Link(string dir, string exe)
	{
		// 圖示明確指到安裝資料夾裡的 secretary.ico，不靠 RUN_5.exe 內嵌圖示（舊版 RUN_5 沒有，重開機後會變成空白圖示）。
		Link(dir, exe, "Outlook AI 秘書.lnk", Path.Combine(Path.GetDirectoryName(exe), "assets\\icons\\secretary.ico"));
	}

	public static void Link(string dir, string target, string name, string icon)
	{
		Type t = Type.GetTypeFromProgID("WScript.Shell", true);
		dynamic shell = Activator.CreateInstance(t);
		string text = Path.Combine(dir, name);
		// 已有同名捷徑且指向同一個程式時，只補上圖示；指向別處的捷徑不動。
		if (File.Exists(text))
		{
			dynamic old = shell.CreateShortcut(text);
			if (string.Equals((string)old.TargetPath, target, StringComparison.OrdinalIgnoreCase) && icon != null && File.Exists(icon))
			{
				old.IconLocation = icon;
				old.Save();
			}
		}
		else
		{
			dynamic lnk = shell.CreateShortcut(text);
			lnk.TargetPath = target;
			lnk.WorkingDirectory = Path.GetDirectoryName(target);
			if (icon != null && File.Exists(icon))
			{
				lnk.IconLocation = icon;
			}
			lnk.Save();
		}
	}

	public static void Style(Form f, string title, int height)
	{
		f.Text = title;
		// 視窗與工作列圖示：和程式一樣的信封（取自本 exe 的圖示）。
		try { f.Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }
		f.Font = new Font("Microsoft JhengHei UI", 10f);
		f.AutoScaleMode = AutoScaleMode.Dpi;
		f.ClientSize = new Size(500, height);
		f.StartPosition = FormStartPosition.CenterScreen;
		f.FormBorderStyle = FormBorderStyle.FixedSingle;
		f.MaximizeBox = false;
		f.BackColor = Color.White;
		f.ForeColor = Color.FromArgb(18, 52, 72);
	}

	public static Label Text(Form f, string s, int y, int h, bool big)
	{
		Label label = new Label();
		label.Text = s;
		label.Left = 24;
		label.Top = y;
		label.Width = 454;
		label.Height = h;
		label.AutoEllipsis = true;
		if (big)
		{
			label.Font = new Font(f.Font.FontFamily, 15f, FontStyle.Bold);
		}
		f.Controls.Add(label);
		return label;
	}

	public static CheckBox Choice(Form f, string s, int y, bool val)
	{
		CheckBox checkBox = new CheckBox();
		checkBox.Text = s;
		checkBox.Checked = val;
		checkBox.Left = 25;
		checkBox.Top = y;
		checkBox.Width = 455;
		checkBox.Height = 30;
		f.Controls.Add(checkBox);
		return checkBox;
	}

	public static Button Btn(Form f, string s, int x, int y, int w)
	{
		Button button = new Button();
		button.Left = x;
		button.Top = y;
		button.Width = w;
		button.Height = 39;
		button.Text = s;
		button.FlatStyle = FlatStyle.Flat;
		button.BackColor = Color.FromArgb(17, 91, 111);
		button.ForeColor = Color.White;
		button.FlatAppearance.BorderSize = 0;
		f.Controls.Add(button);
		return button;
	}
}
